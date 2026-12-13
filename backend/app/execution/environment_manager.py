"""Target sandbox image environment inventory manager (Owner: Member 4)."""

from __future__ import annotations

import json
import logging
import math
import threading
from dataclasses import dataclass
from typing import Any

import docker
from docker.errors import DockerException, ImageNotFound
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import Settings
from app.schemas.dtos import Environment

logger = logging.getLogger(__name__)

_SUPPORTED_PROFILES: tuple[str, ...] = ("cpu-ml",)
_PROBE_TIMEOUT_SECONDS = 20
_MAX_PROBE_ERROR_CHARS = 500

_PROBE_SCRIPT = """
import importlib.metadata
import json
import platform
import sys

packages = {}
for dist in importlib.metadata.distributions():
    name = dist.metadata.get("Name") if dist.metadata else None
    if name:
        packages[name.strip().lower()] = str(dist.version or "")

print(json.dumps({
    "python_version": sys.version.split()[0],
    "platform": platform.platform(),
    "packages": dict(sorted(packages.items())),
}))
""".strip()


class SandboxUnavailableError(RuntimeError):
    """Raised when the Docker daemon, sandbox profile, or target image is unavailable."""

    def __init__(self, message: str = "Sandbox environment is unavailable.") -> None:
        super().__init__(message)
        self.code = "SANDBOX_UNAVAILABLE"
        self.message = message


@dataclass(frozen=True)
class ProfileSpec:
    """Immutable resource and image policy for a sandbox execution profile."""

    name: str
    image: str
    memory: str
    cpus: float
    pids: int
    cell_timeout_seconds: int
    run_timeout_seconds: int
    network_enabled: bool = False


class _ProbePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    python_version: str = Field(min_length=1)
    platform: str = Field(min_length=1)
    packages: dict[str, str]


_ENV_CACHE: dict[tuple[str, str], Environment] = {}
_CACHE_LOCK = threading.Lock()


def clear_environment_cache() -> None:
    """Clear the in-memory environment inventory cache (primarily for tests)."""
    with _CACHE_LOCK:
        _ENV_CACHE.clear()


def get_profile_spec(
    profile: str = "cpu-ml",
    *,
    settings: Settings | None = None,
) -> ProfileSpec:
    """Validate a sandbox profile name and resolve its immutable policy settings."""
    if not isinstance(profile, str) or profile not in _SUPPORTED_PROFILES:
        raise ValueError(
            f"Unknown sandbox profile {profile!r}. Supported profiles: {', '.join(_SUPPORTED_PROFILES)}."
        )

    cfg = settings or Settings.from_env()
    image = cfg.sandbox_image.strip()
    memory = cfg.sandbox_memory.strip()
    if not image:
        raise ValueError("SANDBOX_IMAGE must be a non-empty image reference.")
    if not memory:
        raise ValueError("SANDBOX_MEMORY must be a non-empty memory limit.")
    if not math.isfinite(cfg.sandbox_cpus) or cfg.sandbox_cpus <= 0:
        raise ValueError("SANDBOX_CPUS must be a finite number greater than 0.")
    if cfg.sandbox_pids <= 0:
        raise ValueError("SANDBOX_PIDS must be greater than 0.")
    if cfg.cell_timeout_seconds <= 0 or cfg.run_timeout_seconds <= 0:
        raise ValueError("Sandbox timeouts must be greater than 0.")

    return ProfileSpec(
        name=profile,
        image=image,
        memory=memory,
        cpus=cfg.sandbox_cpus,
        pids=cfg.sandbox_pids,
        cell_timeout_seconds=cfg.cell_timeout_seconds,
        run_timeout_seconds=cfg.run_timeout_seconds,
        network_enabled=False,
    )


def _decode_log_bytes(raw: bytes | str | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


def is_timeout_error(exc: BaseException) -> bool:
    """Detect timeout exceptions across direct raises and requests/urllib3 wrappers."""
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        cur = stack.pop()
        if id(cur) in seen:
            continue
        seen.add(id(cur))
        if isinstance(cur, TimeoutError) or "timeout" in type(cur).__name__.lower():
            return True
        if cur.__cause__ is not None:
            stack.append(cur.__cause__)
        if cur.__context__ is not None:
            stack.append(cur.__context__)
        for arg in getattr(cur, "args", ()):
            if isinstance(arg, BaseException):
                stack.append(arg)
    return False


def _probe_image_environment(client: Any, spec: ProfileSpec, image_id: str) -> Environment:
    """Run an ephemeral read-only probe container inside the target image."""
    container = None
    try:
        container = client.containers.create(
            image=image_id,
            entrypoint=["python"],
            command=["-c", _PROBE_SCRIPT],
            network_mode="none",
            user="sandboxuser",
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            read_only=True,
            tmpfs={"/tmp": "rw,nosuid,nodev,size=64m"},
            mem_limit=spec.memory,
            memswap_limit=spec.memory,
            nano_cpus=int(spec.cpus * 1_000_000_000),
            pids_limit=spec.pids,
            environment={
                "PYTHONDONTWRITEBYTECODE": "1",
                "HOME": "/tmp/sandboxhome",
            },
            labels={
                "notebookguard.managed": "true",
                "notebookguard.purpose": "env-probe",
            },
        )
        container.start()

        try:
            wait_result = container.wait(timeout=_PROBE_TIMEOUT_SECONDS)
        except Exception as exc:
            try:
                container.kill()
            except (DockerException, OSError) as kill_exc:
                logger.debug("Failed to kill timed-out probe container: %s", kill_exc)
            if is_timeout_error(exc):
                raise SandboxUnavailableError(
                    f"Sandbox environment probe timed out after {_PROBE_TIMEOUT_SECONDS}s for image '{spec.image}'."
                ) from exc
            raise SandboxUnavailableError(
                f"Sandbox environment probe failed while waiting on container: {exc}"
            ) from exc

        status_code = (
            wait_result.get("StatusCode", -1)
            if isinstance(wait_result, dict)
            else -1
        )
        stdout_text = _decode_log_bytes(container.logs(stdout=True, stderr=False)).strip()
        stderr_text = _decode_log_bytes(container.logs(stdout=False, stderr=True)).strip()

        if status_code != 0:
            snippet = (stderr_text or stdout_text)[:_MAX_PROBE_ERROR_CHARS]
            raise SandboxUnavailableError(
                f"Sandbox environment probe exited with code {status_code}: {snippet}"
            )

        try:
            raw_payload = json.loads(stdout_text)
            probe = _ProbePayload.model_validate(raw_payload)
        except (json.JSONDecodeError, ValidationError) as exc:
            raise SandboxUnavailableError(
                f"Sandbox environment probe returned invalid inventory payload: {exc}"
            ) from exc

        return Environment(
            image_id=image_id,
            python_version=probe.python_version,
            platform=probe.platform,
            packages=probe.packages,
            network_enabled=False,
            resource_hashes={},
        )
    except SandboxUnavailableError:
        raise
    except (DockerException, OSError) as exc:
        raise SandboxUnavailableError(
            f"Failed to probe sandbox image '{spec.image}': {exc}"
        ) from exc
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except (DockerException, OSError) as rm_exc:
                logger.debug("Failed to remove probe container: %s", rm_exc)


def get_environment(
    profile: str = "cpu-ml",
    *,
    settings: Settings | None = None,
    docker_client: Any = None,
    force_refresh: bool = False,
) -> Environment:
    """Inspect the target sandbox image (not the Flask host interpreter)."""
    spec = get_profile_spec(profile, settings=settings)

    owns_client = docker_client is None
    client = docker_client
    try:
        if client is None:
            try:
                client = docker.from_env()
            except (DockerException, OSError) as exc:
                raise SandboxUnavailableError(
                    f"Docker daemon is unavailable: {exc}"
                ) from exc

        try:
            ping_ok = client.ping()
        except (DockerException, OSError, TimeoutError) as exc:
            raise SandboxUnavailableError(
                f"Docker daemon ping failed: {exc}"
            ) from exc
        if ping_ok is False:
            raise SandboxUnavailableError("Docker daemon ping returned false.")

        try:
            image = client.images.get(spec.image)
        except ImageNotFound as exc:
            raise SandboxUnavailableError(
                f"Sandbox image '{spec.image}' not found. Build it before running analyses."
            ) from exc
        except (DockerException, OSError) as exc:
            raise SandboxUnavailableError(
                f"Failed to inspect sandbox image '{spec.image}': {exc}"
            ) from exc

        image_id = str(getattr(image, "id", "") or "").strip()
        if not image_id:
            raise SandboxUnavailableError(
                f"Inspected sandbox image '{spec.image}' has no immutable image ID."
            )

        cache_key = (spec.name, image_id)
        if not force_refresh:
            with _CACHE_LOCK:
                cached = _ENV_CACHE.get(cache_key)
                if cached is not None:
                    return cached.model_copy(deep=True)

        env = _probe_image_environment(client, spec, image_id)
        with _CACHE_LOCK:
            stale_keys = [
                key for key in _ENV_CACHE if key[0] == spec.name and key != cache_key
            ]
            for stale_key in stale_keys:
                del _ENV_CACHE[stale_key]
            _ENV_CACHE[cache_key] = env
        return env.model_copy(deep=True)
    finally:
        if owns_client and client is not None and hasattr(client, "close"):
            try:
                client.close()
            except (DockerException, OSError) as close_exc:
                logger.debug("Failed to close Docker client: %s", close_exc)

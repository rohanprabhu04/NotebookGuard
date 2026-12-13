"""Docker SDK container lifecycle, isolation, timeout, and orphan cleanup manager (Owner: Member 4)."""

from __future__ import annotations

import logging
import math
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, TypeVar

import docker
from docker.errors import DockerException

from app.execution.environment_manager import (
    ProfileSpec,
    SandboxUnavailableError,
    is_timeout_error,
)

logger = logging.getLogger(__name__)

MANAGED_LABEL_KEY = "notebookguard.managed"
MANAGED_LABEL_VALUE = "true"
EXECUTION_ID_LABEL_KEY = "notebookguard.execution_id"
RUNNER_ENTRYPOINT: tuple[str, ...] = ("python", "/opt/notebookguard/runner.py")

_EXECUTION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_SAFE_BASENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")

_LOG_TAIL_LINES = 200
_MAX_LOG_BYTES = 64 * 1024
_MAX_LOG_CHARS = 8000
_TMPFS_SPEC = {"/tmp": "rw,nosuid,nodev,size=256m"}

_SANITIZED_CONTAINER_ENV: dict[str, str] = {
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONUNBUFFERED": "1",
    "HOME": "/tmp/sandboxhome",
    "MPLBACKEND": "Agg",
    "MPLCONFIGDIR": "/tmp/matplotlib",
    "IPYTHONDIR": "/tmp/ipython",
    "JUPYTER_CONFIG_DIR": "/tmp/jupyter",
    "JUPYTER_DATA_DIR": "/tmp/jupyter_data",
    "JUPYTER_RUNTIME_DIR": "/tmp/jupyter_runtime",
}

T = TypeVar("T")


@dataclass(frozen=True)
class StagedResource:
    """Host-verified supporting file to stage read-only into /workspace."""

    relative_path: str
    source_path: Path


@dataclass(frozen=True)
class ContainerRunOutcome:
    """Host-observed result of a single isolated sandbox container execution."""

    execution_id: str
    image_id: str
    exit_code: int | None
    timed_out: bool
    oom_killed: bool
    duration_ms: int
    stdout_tail: str
    stderr_tail: str


def validate_execution_id(execution_id: str) -> str:
    if not isinstance(execution_id, str) or not _EXECUTION_ID_RE.match(execution_id):
        raise ValueError(f"Invalid execution_id for container execution: {execution_id!r}")
    return execution_id


def validate_staged_relative_path(relative_path: str) -> str:
    """Validate canonical staged resource path ('requirements.txt' or 'data/<basename>')."""
    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("Staged relative_path must be a non-empty string.")
    if "\x00" in relative_path or "\\" in relative_path or relative_path.startswith("/"):
        raise ValueError(f"Unsafe staged relative_path rejected: {relative_path!r}")
    if len(relative_path) >= 2 and relative_path[1] == ":" and relative_path[0].isalpha():
        raise ValueError(f"Drive-prefixed staged relative_path rejected: {relative_path!r}")

    posix = PurePosixPath(relative_path)
    parts = posix.parts
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Path traversal rejected in staged relative_path: {relative_path!r}")

    if parts == ("requirements.txt",):
        return "requirements.txt"

    if len(parts) == 2 and parts[0] == "data":
        basename = parts[1]
        if not _SAFE_BASENAME_RE.match(basename):
            raise ValueError(f"Unsafe staged data filename rejected: {relative_path!r}")
        return f"data/{basename}"

    raise ValueError(
        f"Unsupported staged relative_path {relative_path!r}; expected 'requirements.txt' or 'data/<basename>'."
    )


def _read_bounded_logs(
    container: Any,
    *,
    stdout: bool,
    stderr: bool,
    max_bytes: int = _MAX_LOG_BYTES,
    max_chars: int = _MAX_LOG_CHARS,
) -> str:
    """Read container logs with hard byte and character limits to prevent memory spikes."""
    raw_or_stream = container.logs(
        stdout=stdout,
        stderr=stderr,
        tail=_LOG_TAIL_LINES,
        stream=True,
    )
    try:
        if isinstance(raw_or_stream, (bytes, bytearray)):
            raw_bytes = bytes(raw_or_stream[-max_bytes:])
            text = raw_bytes.decode("utf-8", errors="replace")
        elif isinstance(raw_or_stream, str):
            text = raw_or_stream
        else:
            chunks: list[bytes] = []
            total = 0
            truncated_bytes = False
            for item in raw_or_stream:
                chunk = (
                    bytes(item)
                    if isinstance(item, (bytes, bytearray))
                    else str(item).encode("utf-8", errors="replace")
                )
                remaining = max_bytes - total
                if remaining <= 0:
                    truncated_bytes = True
                    break
                if len(chunk) > remaining:
                    chunks.append(chunk[:remaining])
                    total += remaining
                    truncated_bytes = True
                    break
                chunks.append(chunk)
                total += len(chunk)
            text = b"".join(chunks).decode("utf-8", errors="replace")
            if truncated_bytes and len(text) <= max_chars:
                suffix = "\n... [truncated]"
                if max_chars <= len(suffix):
                    return text[:max_chars]
                if len(text) + len(suffix) <= max_chars:
                    return text + suffix
                return text[: max_chars - len(suffix)] + suffix
    finally:
        if hasattr(raw_or_stream, "close"):
            try:
                raw_or_stream.close()
            except (DockerException, OSError):
                pass

    if len(text) <= max_chars:
        return text
    marker = "... [truncated]\n"
    keep = max(0, max_chars - len(marker))
    return marker + text[-keep:]


def _chmod_best_effort(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _remove_tree(root: Path) -> None:
    """Recursively remove a temporary directory tree, clearing read-only bits if needed."""

    def _handle_remove_error(func: Any, path: str, exc: Any) -> None:
        try:
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
            func(path)
        except OSError as retry_exc:
            logger.warning(
                "Failed to delete temp path '%s': %s (original: %s)",
                path,
                retry_exc,
                exc,
            )

    if sys.version_info >= (3, 12):
        shutil.rmtree(root, onexc=_handle_remove_error)
    else:
        shutil.rmtree(root, onerror=_handle_remove_error)


def _stage_workspace(
    execution_id: str,
    notebook_bytes: bytes,
    resources: Sequence[StagedResource],
) -> tuple[Path, Path, Path, Path]:
    """Create isolated host temp directories and stage notebook + read-only resources."""
    if not isinstance(notebook_bytes, (bytes, bytearray)) or len(notebook_bytes) == 0:
        raise ValueError("notebook_bytes must be non-empty bytes.")

    seen_paths: set[str] = set()
    validated_resources: list[tuple[str, Path]] = []
    for res in resources:
        rel = validate_staged_relative_path(res.relative_path)
        if rel in seen_paths:
            raise ValueError(f"Duplicate staged resource relative_path: {rel!r}")
        seen_paths.add(rel)

        src = Path(res.source_path)
        if src.is_symlink() or not src.is_file():
            raise ValueError(f"Staged resource source must be a regular non-symlink file: {src}")
        validated_resources.append((rel, src))

    base_tmp = Path(tempfile.mkdtemp(prefix=f"nbg_exec_{execution_id}_"))
    try:
        inputs_dir = base_tmp / "inputs"
        work_dir = base_tmp / "work"
        out_dir = work_dir / "out"

        inputs_dir.mkdir(parents=True, exist_ok=True)
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        _chmod_best_effort(base_tmp, 0o755)
        _chmod_best_effort(inputs_dir, 0o755)
        _chmod_best_effort(work_dir, 0o755)
        _chmod_best_effort(out_dir, 0o777)

        for rel, src in validated_resources:
            dest = inputs_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            _chmod_best_effort(dest.parent, 0o755)
            shutil.copyfile(src, dest)
            _chmod_best_effort(dest, 0o444)

        input_nb_path = work_dir / "input.ipynb"
        input_nb_path.write_bytes(bytes(notebook_bytes))
        _chmod_best_effort(input_nb_path, 0o444)

        return base_tmp, inputs_dir, work_dir, out_dir
    except Exception:
        _remove_tree(base_tmp)
        raise


def _read_container_state(container: Any) -> tuple[int | None, bool]:
    """Inspect container attrs for ExitCode and OOMKilled after wait/kill."""
    exit_code: int | None = None
    oom_killed = False
    try:
        if hasattr(container, "reload"):
            container.reload()
        attrs = getattr(container, "attrs", None)
        if isinstance(attrs, dict):
            state = attrs.get("State")
            if isinstance(state, dict):
                raw_code = state.get("ExitCode")
                if isinstance(raw_code, int):
                    exit_code = raw_code
                oom_killed = bool(state.get("OOMKilled", False))
    except (DockerException, OSError) as exc:
        logger.debug("Unable to inspect container state: %s", exc)
    return exit_code, oom_killed


def _build_runner_command(cell_timeout_seconds: int) -> list[str]:
    if cell_timeout_seconds <= 0:
        raise ValueError("cell_timeout_seconds must be positive.")
    return [
        "--input",
        "/work/input.ipynb",
        "--output-notebook",
        "/work/out/executed.ipynb",
        "--output-result",
        "/work/out/result.json",
        "--workdir",
        "/workspace",
        "--cell-timeout",
        str(cell_timeout_seconds),
    ]


def run_notebook_container(
    *,
    execution_id: str,
    image_id: str,
    notebook_bytes: bytes,
    resources: Sequence[StagedResource],
    spec: ProfileSpec,
    docker_client: Any = None,
    on_outputs: Callable[[ContainerRunOutcome, Path], T] | None = None,
) -> tuple[ContainerRunOutcome, T | None]:
    """Execute a notebook inside a fresh hardened container with wall-clock timeout and cleanup.

    If ``on_outputs`` is supplied, it is invoked with ``(outcome, out_dir)`` after the
    container stops and before the ``finally`` block removes the container and deletes
    all staged host temporary directories.
    """
    exec_id = validate_execution_id(execution_id)
    target_image = image_id.strip() if isinstance(image_id, str) else ""
    if not target_image:
        raise ValueError("image_id must be a non-empty immutable image reference.")
    if not math.isfinite(spec.cpus) or spec.cpus <= 0:
        raise ValueError("spec.cpus must be finite and greater than 0.")
    if spec.pids <= 0 or spec.cell_timeout_seconds <= 0 or spec.run_timeout_seconds <= 0:
        raise ValueError("spec limits and timeouts must be positive.")

    base_tmp, inputs_dir, work_dir, out_dir = _stage_workspace(
        exec_id, notebook_bytes, resources
    )

    owns_client = docker_client is None
    client = docker_client
    container = None
    run_start = time.monotonic()

    try:
        if client is None:
            try:
                client = docker.from_env()
            except (DockerException, OSError) as exc:
                raise SandboxUnavailableError(
                    f"Docker daemon is unavailable: {exc}"
                ) from exc

        try:
            container = client.containers.create(
                image=target_image,
                entrypoint=list(RUNNER_ENTRYPOINT),
                command=_build_runner_command(spec.cell_timeout_seconds),
                network_mode="none",
                user="sandboxuser",
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                read_only=True,
                tmpfs=dict(_TMPFS_SPEC),
                mem_limit=spec.memory,
                memswap_limit=spec.memory,
                nano_cpus=int(spec.cpus * 1_000_000_000),
                pids_limit=spec.pids,
                working_dir="/workspace",
                volumes={
                    str(inputs_dir.resolve()): {"bind": "/workspace", "mode": "ro"},
                    str(work_dir.resolve()): {"bind": "/work", "mode": "rw"},
                },
                environment=dict(_SANITIZED_CONTAINER_ENV),
                labels={
                    MANAGED_LABEL_KEY: MANAGED_LABEL_VALUE,
                    EXECUTION_ID_LABEL_KEY: exec_id,
                },
            )
            container.start()
        except (DockerException, OSError) as exc:
            raise SandboxUnavailableError(
                f"Failed to start sandbox container for execution '{exec_id}': {exc}"
            ) from exc

        timed_out = False
        wait_exit_code: int | None = None
        try:
            wait_res = container.wait(timeout=spec.run_timeout_seconds)
            if isinstance(wait_res, dict) and isinstance(wait_res.get("StatusCode"), int):
                wait_exit_code = wait_res["StatusCode"]
        except Exception as exc:
            if is_timeout_error(exc):
                timed_out = True
                try:
                    container.kill()
                except (DockerException, OSError) as kill_exc:
                    logger.debug(
                        "Failed to kill timed-out container for execution '%s': %s",
                        exec_id,
                        kill_exc,
                    )
                try:
                    container.wait(timeout=5)
                except (DockerException, OSError, TimeoutError) as post_kill_exc:
                    logger.debug(
                        "Post-kill wait failed for execution '%s': %s",
                        exec_id,
                        post_kill_exc,
                    )
            else:
                raise SandboxUnavailableError(
                    f"Sandbox container wait failed for execution '{exec_id}': {exc}"
                ) from exc

        inspected_code, oom_killed = _read_container_state(container)
        exit_code = inspected_code if inspected_code is not None else wait_exit_code
        if oom_killed and exit_code is None:
            exit_code = 137

        try:
            stdout_tail = _read_bounded_logs(container, stdout=True, stderr=False)
            stderr_tail = _read_bounded_logs(container, stdout=False, stderr=True)
        except (DockerException, OSError) as log_exc:
            logger.debug("Unable to read container logs for '%s': %s", exec_id, log_exc)
            stdout_tail = ""
            stderr_tail = ""

        duration_ms = max(0, round((time.monotonic() - run_start) * 1000))
        outcome = ContainerRunOutcome(
            execution_id=exec_id,
            image_id=target_image,
            exit_code=exit_code,
            timed_out=timed_out,
            oom_killed=oom_killed,
            duration_ms=duration_ms,
            stdout_tail=stdout_tail,
            stderr_tail=stderr_tail,
        )

        collected = on_outputs(outcome, out_dir) if on_outputs is not None else None
        return outcome, collected
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except (DockerException, OSError) as rm_exc:
                logger.warning(
                    "Failed to remove sandbox container for execution '%s': %s",
                    exec_id,
                    rm_exc,
                )

        if owns_client and client is not None and hasattr(client, "close"):
            try:
                client.close()
            except (DockerException, OSError) as close_exc:
                logger.debug("Failed to close Docker client: %s", close_exc)

        _remove_tree(base_tmp)


def _container_age_seconds(container: Any) -> float | None:
    attrs = getattr(container, "attrs", None)
    if not isinstance(attrs, dict):
        return None
    created_raw = attrs.get("Created")
    if not isinstance(created_raw, str) or not created_raw.strip():
        return None
    normalized = created_raw.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    # Truncate sub-microsecond nanoseconds (e.g. Docker RFC3339Nano) for Python fromisoformat
    match = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(.*)$", normalized)
    if match:
        frac = (match.group(2) or "")[:6]
        normalized = f"{match.group(1)}{('.' + frac) if frac else ''}{match.group(3)}"
    try:
        created_dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if created_dt.tzinfo is None:
        created_dt = created_dt.replace(tzinfo=UTC)
    return max(0.0, (datetime.now(UTC) - created_dt).total_seconds())


def sweep_orphan_containers(
    *,
    docker_client: Any = None,
    max_age_seconds: int | None = None,
    raise_on_unavailable: bool = False,
) -> int:
    """Remove stale containers bearing the NotebookGuard managed label only."""
    if max_age_seconds is not None and max_age_seconds < 0:
        raise ValueError("max_age_seconds must be >= 0 when provided.")

    owns_client = docker_client is None
    client = docker_client
    removed = 0
    try:
        if client is None:
            try:
                client = docker.from_env()
            except (DockerException, OSError) as exc:
                if raise_on_unavailable:
                    raise SandboxUnavailableError(
                        f"Docker daemon is unavailable for orphan sweep: {exc}"
                    ) from exc
                logger.debug("Skipping orphan container sweep (Docker unavailable): %s", exc)
                return 0

        try:
            containers = client.containers.list(
                all=True,
                filters={"label": f"{MANAGED_LABEL_KEY}={MANAGED_LABEL_VALUE}"},
            )
        except (DockerException, OSError) as exc:
            if raise_on_unavailable:
                raise SandboxUnavailableError(
                    f"Failed to list managed containers for orphan sweep: {exc}"
                ) from exc
            logger.debug("Skipping orphan container sweep (list failed): %s", exc)
            return 0

        for container in containers:
            labels = getattr(container, "labels", None)
            if not isinstance(labels, dict):
                attrs = getattr(container, "attrs", None)
                labels = (
                    (attrs.get("Config") or {}).get("Labels")
                    if isinstance(attrs, dict)
                    else None
                )
            # Defense-in-depth: never remove containers not explicitly labeled as NotebookGuard-managed.
            if not isinstance(labels, dict) or labels.get(MANAGED_LABEL_KEY) != MANAGED_LABEL_VALUE:
                continue

            if max_age_seconds is not None:
                age = _container_age_seconds(container)
                if age is None:
                    logger.debug(
                        "Skipping managed container with unparseable Created timestamp during max_age sweep."
                    )
                    continue
                if age < max_age_seconds:
                    continue

            try:
                container.remove(force=True)
                removed += 1
            except (DockerException, OSError) as rm_exc:
                logger.warning("Failed to remove orphan container: %s", rm_exc)

        return removed
    finally:
        if owns_client and client is not None and hasattr(client, "close"):
            try:
                client.close()
            except (DockerException, OSError) as close_exc:
                logger.debug("Failed to close Docker client after orphan sweep: %s", close_exc)

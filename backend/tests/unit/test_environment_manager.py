"""Unit tests for Phase 2: target sandbox environment inventory manager."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
import requests
from app.config import Settings
from app.execution import environment_manager as em
from app.execution.environment_manager import (
    SandboxUnavailableError,
    clear_environment_cache,
    get_environment,
    get_profile_spec,
)
from app.schemas.dtos import Environment
from docker.errors import DockerException, ImageNotFound


@pytest.fixture(autouse=True)
def _reset_env_cache() -> None:
    clear_environment_cache()
    yield
    clear_environment_cache()


class _FakeContainer:
    def __init__(
        self,
        *,
        status_code: int = 0,
        stdout: bytes | str = b"",
        stderr: bytes | str = b"",
        wait_exc: Exception | None = None,
    ) -> None:
        self._status_code = status_code
        self._stdout = stdout
        self._stderr = stderr
        self._wait_exc = wait_exc
        self.started = False
        self.killed = False
        self.removed_force: list[bool] = []
        self.wait_timeouts: list[Any] = []

    def start(self) -> None:
        self.started = True

    def wait(self, **kwargs: Any) -> dict[str, int]:
        self.wait_timeouts.append(kwargs.get("timeout"))
        if self._wait_exc is not None:
            raise self._wait_exc
        return {"StatusCode": self._status_code}

    def logs(self, *, stdout: bool = True, stderr: bool = True) -> bytes | str:
        if stdout and not stderr:
            return self._stdout
        if stderr and not stdout:
            return self._stderr
        return self._stdout

    def kill(self) -> None:
        self.killed = True

    def remove(self, *, force: bool = False) -> None:
        self.removed_force.append(force)


class _FakeContainers:
    def __init__(self, container_factory) -> None:
        self._factory = container_factory
        self.create_calls: list[dict[str, Any]] = []
        self.created_containers: list[_FakeContainer] = []

    def create(self, **kwargs: Any) -> _FakeContainer:
        self.create_calls.append(kwargs)
        c = self._factory()
        self.created_containers.append(c)
        return c


class _FakeImages:
    def __init__(self, image_id: str = "sha256:image-111", exc: Exception | None = None) -> None:
        self.image_id = image_id
        self.exc = exc
        self.requested: list[str] = []

    def get(self, name: str) -> SimpleNamespace:
        self.requested.append(name)
        if self.exc is not None:
            raise self.exc
        return SimpleNamespace(id=self.image_id)


class _FakeDockerClient:
    def __init__(
        self,
        *,
        ping_result: bool = True,
        ping_exc: Exception | None = None,
        images: _FakeImages | None = None,
        container_factory=None,
    ) -> None:
        self._ping_result = ping_result
        self._ping_exc = ping_exc
        self.images = images or _FakeImages()
        self.containers = _FakeContainers(
            container_factory
            or (
                lambda: _FakeContainer(
                    stdout=json.dumps(
                        {
                            "python_version": "3.11.12",
                            "platform": "Linux-6.6.0-x86_64-with-glibc2.36",
                            "packages": {
                                "numpy": "2.4.6",
                                "pandas": "3.1.2",
                                "scikit-learn": "1.9.1",
                            },
                        }
                    ).encode("utf-8")
                )
            )
        )
        self.ping_calls = 0
        self.closed = False

    def ping(self) -> bool:
        self.ping_calls += 1
        if self._ping_exc is not None:
            raise self._ping_exc
        return self._ping_result

    def close(self) -> None:
        self.closed = True


def test_profile_validation_and_settings_mapping(test_settings: Settings) -> None:
    spec = get_profile_spec("cpu-ml", settings=test_settings)
    assert spec.name == "cpu-ml"
    assert spec.image == test_settings.sandbox_image
    assert spec.memory == test_settings.sandbox_memory
    assert spec.cpus == test_settings.sandbox_cpus
    assert spec.pids == test_settings.sandbox_pids
    assert spec.cell_timeout_seconds == test_settings.cell_timeout_seconds
    assert spec.run_timeout_seconds == test_settings.run_timeout_seconds
    assert spec.network_enabled is False

    for bad_profile in ("gpu-ml", "", "cpu-ml ", "CPU-ML", None):
        with pytest.raises(ValueError, match="Unknown sandbox profile"):
            get_profile_spec(bad_profile, settings=test_settings)  # type: ignore[arg-type]

    bad_settings = Settings(
        database_url=test_settings.database_url,
        storage_root=test_settings.storage_root,
        sandbox_image="   ",
    )
    with pytest.raises(ValueError, match="SANDBOX_IMAGE"):
        get_profile_spec("cpu-ml", settings=bad_settings)

    for bad_cpus in (0.0, -1.0, math.nan, math.inf):
        bad_cpu_settings = Settings(
            database_url=test_settings.database_url,
            storage_root=test_settings.storage_root,
            sandbox_cpus=bad_cpus,
        )
        with pytest.raises(ValueError, match="SANDBOX_CPUS"):
            get_profile_spec("cpu-ml", settings=bad_cpu_settings)


def test_get_environment_probes_container_with_isolation_flags(test_settings: Settings) -> None:
    client = _FakeDockerClient()

    env = get_environment("cpu-ml", settings=test_settings, docker_client=client)

    assert isinstance(env, Environment)
    assert env.image_id == "sha256:image-111"
    assert env.python_version == "3.11.12"
    assert env.platform == "Linux-6.6.0-x86_64-with-glibc2.36"
    assert env.packages == {
        "numpy": "2.4.6",
        "pandas": "3.1.2",
        "scikit-learn": "1.9.1",
    }
    assert env.network_enabled is False
    assert env.resource_hashes == {}

    assert client.ping_calls == 1
    assert client.images.requested == [test_settings.sandbox_image]
    assert len(client.containers.create_calls) == 1

    kwargs = client.containers.create_calls[0]
    assert kwargs["image"] == "sha256:image-111"
    assert kwargs["entrypoint"] == ["python"]
    assert kwargs["command"][0] == "-c"
    assert kwargs["network_mode"] == "none"
    assert kwargs["user"] == "sandboxuser"
    assert kwargs["cap_drop"] == ["ALL"]
    assert kwargs["security_opt"] == ["no-new-privileges:true"]
    assert kwargs["read_only"] is True
    assert "/tmp" in kwargs["tmpfs"]
    assert kwargs["mem_limit"] == test_settings.sandbox_memory
    assert kwargs["memswap_limit"] == test_settings.sandbox_memory
    assert kwargs["nano_cpus"] == int(test_settings.sandbox_cpus * 1_000_000_000)
    assert kwargs["pids_limit"] == test_settings.sandbox_pids
    assert kwargs["labels"] == {
        "notebookguard.managed": "true",
        "notebookguard.purpose": "env-probe",
    }
    assert "AGNES_API_KEY" not in kwargs["environment"]
    assert "DATABASE_URL" not in kwargs["environment"]

    container = client.containers.created_containers[0]
    assert container.started is True
    assert container.removed_force == [True]


def test_get_environment_caches_by_profile_and_image_id_and_invalidates(test_settings: Settings) -> None:
    client = _FakeDockerClient()

    env1 = get_environment("cpu-ml", settings=test_settings, docker_client=client)
    env1.resource_hashes["data/data.csv"] = "mutated"

    env2 = get_environment("cpu-ml", settings=test_settings, docker_client=client)
    assert len(client.containers.create_calls) == 1
    assert env2.resource_hashes == {}

    # Image rebuilt -> new digest invalidates cache automatically and evicts stale entry
    client.images.image_id = "sha256:image-222"
    env3 = get_environment("cpu-ml", settings=test_settings, docker_client=client)
    assert env3.image_id == "sha256:image-222"
    assert len(client.containers.create_calls) == 2
    assert ("cpu-ml", "sha256:image-111") not in em._ENV_CACHE
    assert ("cpu-ml", "sha256:image-222") in em._ENV_CACHE

    # force_refresh bypasses cache hit
    env4 = get_environment(
        "cpu-ml", settings=test_settings, docker_client=client, force_refresh=True
    )
    assert env4.image_id == "sha256:image-222"
    assert len(client.containers.create_calls) == 3


def test_get_environment_fails_closed_on_docker_errors(test_settings: Settings) -> None:
    # 1. docker.from_env failure
    with (
        patch(
            "app.execution.environment_manager.docker.from_env",
            side_effect=DockerException("no daemon"),
        ),
        pytest.raises(SandboxUnavailableError, match="Docker daemon is unavailable"),
    ):
        get_environment("cpu-ml", settings=test_settings)

    # 2. Ping returns False / raises
    client_bad_ping = _FakeDockerClient(ping_result=False)
    with pytest.raises(SandboxUnavailableError, match="ping returned false"):
        get_environment("cpu-ml", settings=test_settings, docker_client=client_bad_ping)

    # 3. Missing image -> closes owned client and raises SandboxUnavailableError
    owned_client = _FakeDockerClient(images=_FakeImages(exc=ImageNotFound("missing")))
    with (
        patch(
            "app.execution.environment_manager.docker.from_env",
            return_value=owned_client,
        ),
        pytest.raises(SandboxUnavailableError, match="not found"),
    ):
        get_environment("cpu-ml", settings=test_settings)
    assert owned_client.closed is True

    # 4. Empty image ID
    client_empty_id = _FakeDockerClient(images=_FakeImages(image_id=""))
    with pytest.raises(SandboxUnavailableError, match="immutable image ID"):
        get_environment("cpu-ml", settings=test_settings, docker_client=client_empty_id)

    # 5. Daemon down even after cache was populated must still fail closed
    good_client = _FakeDockerClient()
    get_environment("cpu-ml", settings=test_settings, docker_client=good_client)
    down_client = _FakeDockerClient(ping_exc=DockerException("daemon stopped"))
    with pytest.raises(SandboxUnavailableError, match="ping failed"):
        get_environment("cpu-ml", settings=test_settings, docker_client=down_client)


def test_get_environment_cleans_up_on_probe_failure_timeout_and_bad_json(test_settings: Settings) -> None:
    # 1. Non-zero exit code
    failing_container = _FakeContainer(status_code=1, stderr=b"Traceback: import failed")
    client_fail = _FakeDockerClient(container_factory=lambda: failing_container)
    with pytest.raises(SandboxUnavailableError, match="exited with code 1"):
        get_environment("cpu-ml", settings=test_settings, docker_client=client_fail)
    assert failing_container.removed_force == [True]

    # 2. Timeout (TimeoutError and requests.exceptions.ReadTimeout from docker-py) -> kills and removes
    for timeout_exc in (TimeoutError("timed out"), requests.exceptions.ReadTimeout("read timed out")):
        timeout_container = _FakeContainer(wait_exc=timeout_exc)
        client_timeout = _FakeDockerClient(container_factory=lambda c=timeout_container: c)
        with pytest.raises(SandboxUnavailableError, match="timed out"):
            get_environment("cpu-ml", settings=test_settings, docker_client=client_timeout)
        assert timeout_container.killed is True
        assert timeout_container.removed_force == [True]

    # 3. Malformed / invalid schema JSON
    bad_json_container = _FakeContainer(status_code=0, stdout=b"{not json")
    client_bad_json = _FakeDockerClient(container_factory=lambda: bad_json_container)
    with pytest.raises(SandboxUnavailableError, match="invalid inventory payload"):
        get_environment("cpu-ml", settings=test_settings, docker_client=client_bad_json)
    assert bad_json_container.removed_force == [True]

    extra_field_container = _FakeContainer(
        status_code=0,
        stdout=json.dumps(
            {
                "python_version": "3.11.12",
                "platform": "Linux",
                "packages": {},
                "unexpected": 1,
            }
        ).encode("utf-8"),
    )
    client_extra = _FakeDockerClient(container_factory=lambda: extra_field_container)
    with pytest.raises(SandboxUnavailableError, match="invalid inventory payload"):
        get_environment("cpu-ml", settings=test_settings, docker_client=client_extra)
    assert extra_field_container.removed_force == [True]


def test_orchestrator_health_endpoint_integrates_with_get_environment(
    make_test_env, test_settings: Settings
) -> None:
    good_client = _FakeDockerClient()
    _, client_ok, _, _, _ = make_test_env(
        get_environment_fn=lambda profile: get_environment(
            profile, settings=test_settings, docker_client=good_client
        )
    )
    res_ok = client_ok.get("/api/v1/health")
    assert res_ok.status_code == 200
    assert res_ok.get_json()["data"]["sandbox_available"] is True

    bad_client = _FakeDockerClient(images=_FakeImages(exc=ImageNotFound("missing")))
    _, client_down, _, _, _ = make_test_env(
        get_environment_fn=lambda profile: get_environment(
            profile, settings=test_settings, docker_client=bad_client
        )
    )
    res_down = client_down.get("/api/v1/health")
    assert res_down.status_code == 200
    assert res_down.get_json()["data"]["sandbox_available"] is False


def test_probe_script_emits_valid_json_schema() -> None:
    proc = subprocess.run(
        [sys.executable, "-c", em._PROBE_SCRIPT],
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    parsed = em._ProbePayload.model_validate(json.loads(proc.stdout))
    assert parsed.python_version
    assert parsed.platform
    assert "pytest" in parsed.packages

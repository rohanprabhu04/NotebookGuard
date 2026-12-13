"""Unit tests for Phase 3: container lifecycle, isolation flags, timeout, and orphan sweep."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import requests
from app.execution.container_manager import (
    EXECUTION_ID_LABEL_KEY,
    MANAGED_LABEL_KEY,
    MANAGED_LABEL_VALUE,
    RUNNER_ENTRYPOINT,
    StagedResource,
    _read_bounded_logs,
    run_notebook_container,
    sweep_orphan_containers,
    validate_staged_relative_path,
)
from app.execution.environment_manager import ProfileSpec, SandboxUnavailableError
from docker.errors import DockerException


def _sample_spec(
    *,
    cell_timeout: int = 60,
    run_timeout: int = 180,
) -> ProfileSpec:
    return ProfileSpec(
        name="cpu-ml",
        image="notebookguard-sandbox:dev",
        memory="2g",
        cpus=2.0,
        pids=128,
        cell_timeout_seconds=cell_timeout,
        run_timeout_seconds=run_timeout,
        network_enabled=False,
    )


class _FakeContainer:
    def __init__(
        self,
        *,
        wait_result: dict[str, Any] | None = None,
        wait_exc: Exception | None = None,
        attrs: dict[str, Any] | None = None,
        stdout: bytes = b"",
        stderr: bytes = b"",
        labels: dict[str, str] | None = None,
    ) -> None:
        self._wait_result = wait_result if wait_result is not None else {"StatusCode": 0}
        self._wait_exc = wait_exc
        self.attrs = attrs if attrs is not None else {"State": {"ExitCode": 0, "OOMKilled": False}}
        self._stdout = stdout
        self._stderr = stderr
        self.labels = labels if labels is not None else {}
        self.started = False
        self.killed = False
        self.removed_force: list[bool] = []
        self.wait_timeouts: list[Any] = []
        self.reloaded = False

    def start(self) -> None:
        self.started = True

    def wait(self, **kwargs: Any) -> dict[str, Any]:
        self.wait_timeouts.append(kwargs.get("timeout"))
        if self._wait_exc is not None and not self.killed:
            raise self._wait_exc
        return self._wait_result

    def reload(self) -> None:
        self.reloaded = True

    def logs(
        self,
        *,
        stdout: bool = True,
        stderr: bool = True,
        tail: int | None = None,
        stream: bool = False,
    ) -> Any:
        assert tail is not None and tail > 0
        assert stream is True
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
    def __init__(self, container_factory=None, list_items: list[Any] | None = None) -> None:
        self._factory = container_factory or (lambda: _FakeContainer())
        self._list_items = list_items or []
        self.create_calls: list[dict[str, Any]] = []
        self.created_containers: list[_FakeContainer] = []
        self.list_calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> _FakeContainer:
        self.create_calls.append(kwargs)
        c = self._factory()
        self.created_containers.append(c)
        return c

    def list(self, **kwargs: Any) -> list[Any]:
        self.list_calls.append(kwargs)
        return list(self._list_items)


class _FakeDockerClient:
    def __init__(self, container_factory=None, list_items: list[Any] | None = None) -> None:
        self.containers = _FakeContainers(container_factory=container_factory, list_items=list_items)
        self.closed = False

    def close(self) -> None:
        self.closed = True


def test_validate_staged_relative_path_accepts_canonical_and_rejects_unsafe() -> None:
    assert validate_staged_relative_path("requirements.txt") == "requirements.txt"
    assert validate_staged_relative_path("data/data.csv") == "data/data.csv"
    assert validate_staged_relative_path("data/train_v1.parquet") == "data/train_v1.parquet"

    unsafe_paths = (
        "",
        "../secret.txt",
        "data/../secret.txt",
        "data/nested/file.csv",
        "data\\file.csv",
        "/etc/passwd",
        "C:data.csv",
        "data/bad\x00.csv",
        "other.csv",
        "data/",
        "data/.",
        "data/..",
        ".",
        "..",
    )
    for bad in unsafe_paths:
        with pytest.raises(ValueError):
            validate_staged_relative_path(bad)


def test_run_notebook_container_stages_workspace_enforces_flags_and_cleans_up(
    tmp_path: Path,
) -> None:
    csv_src = tmp_path / "source_data.csv"
    csv_src.write_text("x,y\n1,2\n", encoding="utf-8")
    req_src = tmp_path / "reqs.txt"
    req_src.write_text("numpy==2.4.6\n", encoding="utf-8")

    client = _FakeDockerClient()
    observed_paths: dict[str, Path] = {}

    def _collect(outcome, out_dir: Path) -> dict[str, Any]:
        # Staged inputs and workdir must exist during collection and be deleted afterward.
        base_tmp = out_dir.parent.parent
        inputs_dir = base_tmp / "inputs"
        work_dir = base_tmp / "work"
        observed_paths["base_tmp"] = base_tmp
        observed_paths["inputs_dir"] = inputs_dir
        observed_paths["work_dir"] = work_dir

        assert (inputs_dir / "data" / "data.csv").read_text(encoding="utf-8") == "x,y\n1,2\n"
        assert (inputs_dir / "requirements.txt").read_text(encoding="utf-8") == "numpy==2.4.6\n"
        assert (work_dir / "input.ipynb").read_bytes() == b'{"cells":[]}'
        assert out_dir.is_dir()

        (out_dir / "result.json").write_text(json.dumps({"status": "passed"}), encoding="utf-8")
        return {"status": "passed", "exec_id": outcome.execution_id}

    outcome, collected = run_notebook_container(
        execution_id="exec-123",
        image_id="sha256:sandbox-img",
        notebook_bytes=b'{"cells":[]}',
        resources=[
            StagedResource(relative_path="data/data.csv", source_path=csv_src),
            StagedResource(relative_path="requirements.txt", source_path=req_src),
        ],
        spec=_sample_spec(),
        docker_client=client,
        on_outputs=_collect,
    )

    assert collected == {"status": "passed", "exec_id": "exec-123"}
    assert outcome.execution_id == "exec-123"
    assert outcome.image_id == "sha256:sandbox-img"
    assert outcome.exit_code == 0
    assert outcome.timed_out is False
    assert outcome.oom_killed is False

    assert len(client.containers.create_calls) == 1
    kwargs = client.containers.create_calls[0]
    assert kwargs["image"] == "sha256:sandbox-img"
    assert kwargs["entrypoint"] == list(RUNNER_ENTRYPOINT)
    assert kwargs["command"] == [
        "--input",
        "/work/input.ipynb",
        "--output-notebook",
        "/work/out/executed.ipynb",
        "--output-result",
        "/work/out/result.json",
        "--workdir",
        "/workspace",
        "--cell-timeout",
        "60",
    ]
    assert kwargs["network_mode"] == "none"
    assert kwargs["user"] == "sandboxuser"
    assert kwargs["cap_drop"] == ["ALL"]
    assert kwargs["security_opt"] == ["no-new-privileges:true"]
    assert kwargs["read_only"] is True
    assert kwargs["tmpfs"] == {"/tmp": "rw,nosuid,nodev,size=256m"}
    assert kwargs["mem_limit"] == "2g"
    assert kwargs["memswap_limit"] == "2g"
    assert kwargs["nano_cpus"] == 2_000_000_000
    assert kwargs["pids_limit"] == 128
    assert kwargs["working_dir"] == "/workspace"
    assert kwargs["volumes"][str(observed_paths["inputs_dir"].resolve())] == {
        "bind": "/workspace",
        "mode": "ro",
    }
    assert kwargs["volumes"][str(observed_paths["work_dir"].resolve())] == {
        "bind": "/work",
        "mode": "rw",
    }
    assert "AGNES_API_KEY" not in kwargs["environment"]
    assert "DATABASE_URL" not in kwargs["environment"]
    assert kwargs["environment"]["MPLBACKEND"] == "Agg"
    assert kwargs["labels"] == {
        MANAGED_LABEL_KEY: MANAGED_LABEL_VALUE,
        EXECUTION_ID_LABEL_KEY: "exec-123",
    }

    container = client.containers.created_containers[0]
    assert container.started is True
    assert container.wait_timeouts == [180]
    assert container.removed_force == [True]
    assert not observed_paths["base_tmp"].exists()


def test_run_notebook_container_wall_timeout_kills_and_cleans_up() -> None:
    class _FakeReadTimeoutError(Exception):
        pass

    for wait_exc in (
        requests.exceptions.ReadTimeout("wall timeout exceeded"),
        requests.exceptions.ConnectionError(_FakeReadTimeoutError("Read timed out.")),
    ):
        timeout_container = _FakeContainer(
            wait_exc=wait_exc,
            attrs={"State": {"ExitCode": 137, "OOMKilled": False}},
        )
        client = _FakeDockerClient(container_factory=lambda c=timeout_container: c)
        seen_tmp: list[Path] = []

        outcome, _ = run_notebook_container(
            execution_id="exec-timeout",
            image_id="sha256:sandbox-img",
            notebook_bytes=b'{"cells":[]}',
            resources=[],
            spec=_sample_spec(run_timeout=5),
            docker_client=client,
            on_outputs=lambda _o, out_dir, seen=seen_tmp: seen.append(out_dir.parent.parent),
        )

        assert outcome.timed_out is True
        assert outcome.oom_killed is False
        assert timeout_container.killed is True
        assert timeout_container.removed_force == [True]
        assert seen_tmp and not seen_tmp[0].exists()


def test_run_notebook_container_detects_oom_and_bounds_logs() -> None:
    huge_log = ("A" * 20_000).encode("utf-8")

    def _huge_stream() -> Any:
        for _ in range(50):
            yield b"B" * 4096

    oom_container = _FakeContainer(
        wait_result={"StatusCode": 137},
        attrs={"State": {"ExitCode": 137, "OOMKilled": True}},
        stdout=huge_log,
        stderr=_huge_stream(),
    )
    client = _FakeDockerClient(container_factory=lambda: oom_container)

    outcome, _ = run_notebook_container(
        execution_id="exec-oom",
        image_id="sha256:sandbox-img",
        notebook_bytes=b'{"cells":[]}',
        resources=[],
        spec=_sample_spec(),
        docker_client=client,
    )

    assert outcome.oom_killed is True
    assert outcome.exit_code == 137
    assert len(outcome.stdout_tail) <= 8000
    assert outcome.stdout_tail.startswith("... [truncated]\n")
    assert len(outcome.stderr_tail) <= 8000
    assert outcome.stderr_tail.startswith("... [truncated]\n")
    assert oom_container.removed_force == [True]

    # Byte-truncated stream near max_chars must strictly stay <= max_chars
    stream_container = _FakeContainer(stdout=iter([b"x" * 25, b"y" * 25]))
    bounded = _read_bounded_logs(
        stream_container, stdout=True, stderr=False, max_bytes=30, max_chars=35
    )
    assert len(bounded) <= 35
    assert bounded.endswith("\n... [truncated]")


def test_run_notebook_container_rejects_bad_inputs_and_cleans_up_on_hook_error(
    tmp_path: Path,
) -> None:
    csv_src = tmp_path / "data.csv"
    csv_src.write_text("a\n1\n", encoding="utf-8")
    client = _FakeDockerClient()

    with pytest.raises(ValueError, match="execution_id"):
        run_notebook_container(
            execution_id="../bad",
            image_id="sha256:img",
            notebook_bytes=b"{}",
            resources=[],
            spec=_sample_spec(),
            docker_client=client,
        )

    with pytest.raises(ValueError, match="notebook_bytes"):
        run_notebook_container(
            execution_id="exec-1",
            image_id="sha256:img",
            notebook_bytes=b"",
            resources=[],
            spec=_sample_spec(),
            docker_client=client,
        )

    with pytest.raises(ValueError, match="Duplicate"):
        run_notebook_container(
            execution_id="exec-1",
            image_id="sha256:img",
            notebook_bytes=b"{}",
            resources=[
                StagedResource(relative_path="data/data.csv", source_path=csv_src),
                StagedResource(relative_path="data/data.csv", source_path=csv_src),
            ],
            spec=_sample_spec(),
            docker_client=client,
        )

    with (
        patch.object(Path, "is_symlink", return_value=True),
        pytest.raises(ValueError, match="non-symlink"),
    ):
        run_notebook_container(
            execution_id="exec-1",
            image_id="sha256:img",
            notebook_bytes=b"{}",
            resources=[StagedResource(relative_path="data/data.csv", source_path=csv_src)],
            spec=_sample_spec(),
            docker_client=client,
        )

    # Hook failure still removes container and deletes temp workspace
    seen_tmp: list[Path] = []

    def _failing_hook(_outcome, out_dir: Path) -> None:
        seen_tmp.append(out_dir.parent.parent)
        raise RuntimeError("collector blew up")

    with pytest.raises(RuntimeError, match="collector blew up"):
        run_notebook_container(
            execution_id="exec-hook-err",
            image_id="sha256:img",
            notebook_bytes=b"{}",
            resources=[],
            spec=_sample_spec(),
            docker_client=client,
            on_outputs=_failing_hook,
        )
    assert client.containers.created_containers[-1].removed_force == [True]
    assert seen_tmp and not seen_tmp[0].exists()


def test_run_notebook_container_docker_unavailable_cleans_staged_workspace(tmp_path: Path) -> None:
    staging_root = tmp_path / "staging"
    staging_root.mkdir()
    with (
        patch("app.execution.container_manager.tempfile.mkdtemp", return_value=str(staging_root / "run1")),
        patch("app.execution.container_manager.docker.from_env", side_effect=DockerException("down")),
        pytest.raises(SandboxUnavailableError, match="Docker daemon is unavailable"),
    ):
        (staging_root / "run1").mkdir()
        run_notebook_container(
            execution_id="exec-nodocker",
            image_id="sha256:img",
            notebook_bytes=b'{"cells":[]}',
            resources=[],
            spec=_sample_spec(),
        )
    assert not (staging_root / "run1").exists()


def test_sweep_orphan_containers_filters_strictly_by_label_and_age() -> None:
    now = datetime.now(UTC)
    old_ts = (now - timedelta(minutes=10)).isoformat().replace("+00:00", "Z")
    fresh_ts = (now - timedelta(seconds=5)).isoformat().replace("+00:00", "Z")

    old_managed = _FakeContainer(
        labels={MANAGED_LABEL_KEY: MANAGED_LABEL_VALUE, EXECUTION_ID_LABEL_KEY: "old"},
        attrs={"Created": old_ts},
    )
    fresh_managed = _FakeContainer(
        labels={MANAGED_LABEL_KEY: MANAGED_LABEL_VALUE, EXECUTION_ID_LABEL_KEY: "fresh"},
        attrs={"Created": fresh_ts},
    )
    unparseable_managed = _FakeContainer(
        labels={MANAGED_LABEL_KEY: MANAGED_LABEL_VALUE, EXECUTION_ID_LABEL_KEY: "bad-ts"},
        attrs={"Created": "not-a-timestamp"},
    )
    unrelated = _FakeContainer(
        labels={"other.app": "true"},
        attrs={"Created": old_ts},
    )

    client = _FakeDockerClient(
        list_items=[old_managed, fresh_managed, unparseable_managed, unrelated]
    )
    removed = sweep_orphan_containers(docker_client=client, max_age_seconds=60)

    assert removed == 1
    assert client.containers.list_calls == [
        {"all": True, "filters": {"label": f"{MANAGED_LABEL_KEY}={MANAGED_LABEL_VALUE}"}}
    ]
    assert old_managed.removed_force == [True]
    assert fresh_managed.removed_force == []
    assert unparseable_managed.removed_force == []
    assert unrelated.removed_force == []

    # Without max_age_seconds, all managed containers are removed, never unrelated
    removed_all = sweep_orphan_containers(docker_client=client)
    assert removed_all == 3
    assert fresh_managed.removed_force == [True]
    assert unparseable_managed.removed_force == [True]
    assert unrelated.removed_force == []

    # Docker unavailable handling
    with patch("app.execution.container_manager.docker.from_env", side_effect=DockerException("down")):
        assert sweep_orphan_containers() == 0
        with pytest.raises(SandboxUnavailableError):
            sweep_orphan_containers(raise_on_unavailable=True)

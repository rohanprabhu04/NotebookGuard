"""Phase 3 Docker integration & security tests for container_manager.py."""

from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import docker
import nbformat
import pytest
from docker.errors import DockerException

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings
from app.execution.container_manager import (
    MANAGED_LABEL_KEY,
    MANAGED_LABEL_VALUE,
    StagedResource,
    run_notebook_container,
    sweep_orphan_containers,
)
from app.execution.environment_manager import get_environment, get_profile_spec


def _docker_available() -> bool:
    try:
        res = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _managed_container_ids() -> list[str]:
    res = subprocess.run(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            f"label={MANAGED_LABEL_KEY}={MANAGED_LABEL_VALUE}",
            "--format",
            "{{.ID}}",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    return [line.strip() for line in res.stdout.splitlines() if line.strip()]


@pytest.mark.docker
def test_container_manager_live_isolation_ro_inputs_and_cleanup(tmp_path: Path) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        storage_root=tmp_path / "storage",
        sandbox_image="notebookguard-sandbox:dev",
        cell_timeout_seconds=20,
        run_timeout_seconds=60,
    )
    env = get_environment("cpu-ml", settings=settings)
    spec = get_profile_spec("cpu-ml", settings=settings)

    csv_file = tmp_path / "data.csv"
    shutil.copyfile(REPO_ROOT / "benchmarks" / "notebooks" / "data" / "data.csv", csv_file)
    req_file = tmp_path / "requirements.txt"
    req_file.write_text("pandas==3.1.2\n", encoding="utf-8")

    nb = nbformat.v4.new_notebook(
        cells=[
            nbformat.v4.new_code_cell(
                """
import os, socket
import pandas as pd

# 1. Read staged dataset via relative path in /workspace
df = pd.read_csv("data/data.csv")
assert len(df) > 0

# 2. Verify /workspace is read-only
ro_enforced = False
try:
    with open("data/tamper.txt", "w", encoding="utf-8") as fh:
        fh.write("x")
except OSError:
    ro_enforced = True
assert ro_enforced, "/workspace must be mounted read-only"

# 3. Verify outbound network is blocked
net_blocked = False
try:
    socket.create_connection(("1.1.1.1", 80), timeout=1)
except OSError:
    net_blocked = True
assert net_blocked, "network must be disabled"

# 4. Verify no backend secrets leaked
assert "AGNES_API_KEY" not in os.environ
assert "DATABASE_URL" not in os.environ
print("isolation_ok")
""".strip(),
                id="c_isolation",
            )
        ]
    )

    observed: dict[str, Any] = {}

    def _collect(outcome, out_dir: Path) -> dict[str, Any]:
        observed["base_tmp"] = out_dir.parent.parent
        result_data = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert (out_dir / "executed.ipynb").is_file()
        return result_data

    outcome, result_data = run_notebook_container(
        execution_id="phase3-live-iso",
        image_id=env.image_id,
        notebook_bytes=nbformat.writes(nb).encode("utf-8"),
        resources=[
            StagedResource(relative_path="data/data.csv", source_path=csv_file),
            StagedResource(relative_path="requirements.txt", source_path=req_file),
        ],
        spec=spec,
        on_outputs=_collect,
    )

    assert outcome.exit_code == 0
    assert outcome.timed_out is False
    assert outcome.oom_killed is False
    assert result_data is not None
    assert result_data["status"] == "passed"
    assert result_data["cells"][0]["output_excerpt"] == "isolation_ok"
    assert not observed["base_tmp"].exists()
    assert _managed_container_ids() == []


@pytest.mark.docker
def test_container_manager_live_wall_timeout_and_orphan_sweep(tmp_path: Path) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        storage_root=tmp_path / "storage",
        sandbox_image="notebookguard-sandbox:dev",
        cell_timeout_seconds=30,
        run_timeout_seconds=2,
    )
    env = get_environment("cpu-ml", settings=settings)
    spec = get_profile_spec("cpu-ml", settings=settings)

    nb = nbformat.v4.new_notebook(
        cells=[
            nbformat.v4.new_code_cell("import time\ntime.sleep(20)", id="c_inf"),
        ]
    )

    seen_tmp: list[Path] = []
    outcome, _ = run_notebook_container(
        execution_id="phase3-live-timeout",
        image_id=env.image_id,
        notebook_bytes=nbformat.writes(nb).encode("utf-8"),
        resources=[],
        spec=spec,
        on_outputs=lambda _o, out_dir: seen_tmp.append(out_dir.parent.parent),
    )

    assert outcome.timed_out is True
    assert seen_tmp and not seen_tmp[0].exists()
    assert _managed_container_ids() == []

    # Verify sweep_orphan_containers removes only managed containers and leaves unrelated ones
    client = docker.from_env()
    managed_orphan = None
    unrelated = None
    try:
        managed_orphan = client.containers.create(
            image=env.image_id,
            entrypoint=["python"],
            command=["-c", "print('orphan')"],
            network_mode="none",
            labels={MANAGED_LABEL_KEY: MANAGED_LABEL_VALUE, "notebookguard.execution_id": "orphan-1"},
        )
        unrelated = client.containers.create(
            image=env.image_id,
            entrypoint=["python"],
            command=["-c", "print('unrelated')"],
            network_mode="none",
            labels={"unrelated.owner": "keep-me"},
        )

        removed = sweep_orphan_containers(docker_client=client)
        assert removed >= 1
        assert _managed_container_ids() == []

        # Unrelated container must still exist
        unrelated.reload()
        assert unrelated.id is not None
    finally:
        for c in (managed_orphan, unrelated):
            if c is not None:
                with contextlib.suppress(DockerException, OSError):
                    c.remove(force=True)
        client.close()

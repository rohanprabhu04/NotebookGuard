"""Phase 6 security and isolation tests exercising execute_version() and verify()."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import nbformat
import pytest
from docker.errors import DockerException

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings
from app.engines.static_analyzer import analyze_static
from app.execution.container_manager import MANAGED_LABEL_KEY, MANAGED_LABEL_VALUE
from app.execution.controller import execute_version
from app.execution.environment_manager import clear_environment_cache
from app.schemas.dtos import Cell, ResourceRef, Version
from app.services.storage_service import StorageService, compute_sha256
from app.verification.verifier import verify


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


def _stage_notebook_and_csv(
    tmp_path: Path,
    code_cells: list[tuple[str, str]],
    *,
    with_csv: bool = True,
    cell_timeout: int = 20,
    run_timeout: int = 60,
) -> tuple[Settings, StorageService, Version, list[ResourceRef]]:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'nbg.db').as_posix()}",
        storage_root=tmp_path / "storage",
        sandbox_image="notebookguard-sandbox:dev",
        cell_timeout_seconds=cell_timeout,
        run_timeout_seconds=run_timeout,
    )
    storage = StorageService(settings.storage_root)

    nb = nbformat.v4.new_notebook(
        cells=[nbformat.v4.new_code_cell(src, id=cid) for cid, src in code_cells]
    )
    nb_bytes = nbformat.writes(nb).encode("utf-8")
    nb_key = storage.version_notebook_key("nb-sec", "v-sec")
    storage.write_bytes_atomic(nb_key, nb_bytes, overwrite=True)

    version = Version(
        version_id="v-sec",
        notebook_id="nb-sec",
        parent_version_id=None,
        sha256=compute_sha256(nb_bytes),
        created_at="2026-12-14T00:00:00Z",
    )

    refs: list[ResourceRef] = []
    if with_csv:
        csv_bytes = (
            REPO_ROOT / "benchmarks" / "notebooks" / "data" / "data.csv"
        ).read_bytes()
        csv_key = storage.resource_key("nb-sec", "f-csv")
        storage.write_bytes_atomic(csv_key, csv_bytes, overwrite=True)
        refs.append(
            ResourceRef(
                file_id="f-csv",
                relative_path="data/data.csv",
                storage_key=csv_key,
                sha256=compute_sha256(csv_bytes),
            )
        )
    return settings, storage, version, refs


def test_execute_version_unavailable_docker_never_runs_on_host(tmp_path: Path) -> None:
    """When Docker is unreachable, execute_version fails closed as blocked and never executes on host."""
    clear_environment_cache()
    host_marker = tmp_path / "host_should_not_exist.txt"
    settings, storage, version, refs = _stage_notebook_and_csv(
        tmp_path,
        [
            (
                "c_host_guard",
                f"from pathlib import Path\nPath({host_marker.as_posix()!r}).write_text('pwned', encoding='utf-8')",
            )
        ],
        with_csv=False,
    )

    class _UnavailableDocker:
        def ping(self) -> None:
            raise DockerException("Docker daemon unreachable in test")

    ctrl_res = execute_version(
        version,
        refs,
        execution_id="ex-no-docker",
        settings=settings,
        storage=storage,
        docker_client=_UnavailableDocker(),
        staging_root=tmp_path / "staging",
    )

    assert ctrl_res.execution.status == "blocked"
    assert ctrl_res.executed_notebook_artifact_path is None
    assert ctrl_res.logs_artifact_path is None
    assert not host_marker.exists(), "Notebook code must NEVER execute on host when Docker is down"

    verif = verify(ctrl_res.execution, None, [], [])
    assert verif.execution_reproducibility == "not_tested"
    assert verif.scientific_result_reproducibility == "not_tested"


@pytest.mark.docker
def test_security_network_blocked_via_execute_version(tmp_path: Path) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    clear_environment_cache()
    # 1. Explicit urllib/socket failure checks inside container
    settings, storage, version, refs = _stage_notebook_and_csv(
        tmp_path / "case1",
        [
            (
                "c_net_urllib",
                """
import socket, urllib.request
urllib_blocked = False
try:
    urllib.request.urlopen("http://1.1.1.1", timeout=2)
except Exception:
    urllib_blocked = True
assert urllib_blocked, "urllib must fail under --network=none"

sock_blocked = False
try:
    socket.create_connection(("1.1.1.1", 80), timeout=2)
except OSError:
    sock_blocked = True
assert sock_blocked, "socket must fail under --network=none"
print("net_denied_ok")
""".strip(),
            )
        ],
        with_csv=False,
    )
    res1 = execute_version(
        version,
        refs,
        execution_id="ex-sec-net1",
        settings=settings,
        storage=storage,
        staging_root=tmp_path / "staging1",
    )
    assert res1.execution.status == "passed"
    assert res1.execution.environment is not None
    assert res1.execution.environment.network_enabled is False
    assert res1.execution.cells[0].output_excerpt == "net_denied_ok"

    # 2. Uncaught outbound urlopen fails cleanly in sandbox
    settings2, storage2, version2, refs2 = _stage_notebook_and_csv(
        tmp_path / "case2",
        [
            (
                "c_net_fail",
                'import urllib.request\nurllib.request.urlopen("http://1.1.1.1", timeout=2)',
            )
        ],
        with_csv=False,
    )
    res2 = execute_version(
        version2,
        refs2,
        execution_id="ex-sec-net2",
        settings=settings2,
        storage=storage2,
        staging_root=tmp_path / "staging2",
    )
    assert res2.execution.status == "failed"
    assert res2.execution.failed_cell_id == "c_net_fail"


@pytest.mark.docker
def test_security_credential_and_ro_isolation_via_execute_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    clear_environment_cache()
    monkeypatch.setenv("AGNES_API_KEY", "super-secret-agnes-token")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///host-secret.db")

    settings, storage, version, refs = _stage_notebook_and_csv(
        tmp_path,
        [
            (
                "c_creds_fs",
                """
import os
import pandas as pd

assert "AGNES_API_KEY" not in os.environ
assert "DATABASE_URL" not in os.environ
assert os.geteuid() != 0

df = pd.read_csv("data/data.csv")
assert len(df) > 0

ro_data = False
try:
    with open("data/data.csv", "a", encoding="utf-8") as fh:
        fh.write("tamper")
except OSError:
    ro_data = True
assert ro_data, "/workspace/data/data.csv must be read-only"

ro_runner = False
try:
    with open("/opt/notebookguard/runner.py", "a", encoding="utf-8") as fh:
        fh.write("# tamper")
except OSError:
    ro_runner = True
assert ro_runner, "/opt/notebookguard/runner.py must be read-only"
print("creds_and_ro_ok")
""".strip(),
            )
        ],
        with_csv=True,
    )

    host_csv_before = storage.read_bytes(refs[0].storage_key)
    res = execute_version(
        version,
        refs,
        execution_id="ex-sec-creds",
        settings=settings,
        storage=storage,
        staging_root=tmp_path / "staging",
    )

    assert res.execution.status == "passed"
    assert res.execution.cells[0].output_excerpt == "creds_and_ro_ok"
    assert storage.read_bytes(refs[0].storage_key) == host_csv_before


@pytest.mark.docker
def test_security_timeout_and_orphan_cleanup_via_execute_version(tmp_path: Path) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    clear_environment_cache()
    settings, storage, version, refs = _stage_notebook_and_csv(
        tmp_path,
        [
            ("c_loop", "while True:\n    pass"),
            ("c_after", "print('never_reached')"),
        ],
        with_csv=False,
        cell_timeout=30,
        run_timeout=2,
    )

    res = execute_version(
        version,
        refs,
        execution_id="ex-sec-timeout",
        settings=settings,
        storage=storage,
        staging_root=tmp_path / "staging",
    )

    assert res.execution.status == "timeout"
    assert res.execution.completed_code_cells == 0
    assert res.execution.cells[1].status == "not_run"
    assert _managed_container_ids() == []

    verif = verify(res.execution, None, [], [])
    assert verif.execution_reproducibility == "failed"


@pytest.mark.docker
def test_missing_dataset_fails_and_stays_unresolved(tmp_path: Path) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    clear_environment_cache()
    src = "import pandas as pd\ndf = pd.read_csv('data/missing.csv')"
    settings, storage, version, refs = _stage_notebook_and_csv(
        tmp_path,
        [("c_missing", src)],
        with_csv=False,
    )

    res = execute_version(
        version,
        refs,
        execution_id="ex-sec-missing",
        settings=settings,
        storage=storage,
        staging_root=tmp_path / "staging",
    )
    assert res.execution.status == "failed"
    assert res.execution.failed_cell_id == "c_missing"
    assert "FileNotFoundError" in (res.execution.error or "")

    issues = analyze_static(
        [
            Cell(
                cell_id="c_missing",
                cell_index=0,
                cell_type="code",
                source=src,
                execution_count=None,
                saved_outputs=[],
            )
        ],
        [],
        res.execution.environment,
        analysis_id="an-miss",
        version_id=version.version_id,
    )
    verif = verify(res.execution, None, issues, [])
    assert verif.execution_reproducibility == "failed"
    mr_checks = [c for c in verif.checks if c.issue_id is not None]
    assert mr_checks and all(c.status == "failed" for c in mr_checks)
    assert json.loads(Path(res.logs_artifact_path).read_text(encoding="utf-8"))["status"] == "failed"

"""Unit & backend persistence tests for Phase 4: execution controller."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import nbformat
from app.config import Settings
from app.database.repository import Repository
from app.engines.parser import parse_notebook_bytes
from app.engines.report_builder import (
    build_report,
    build_report_package_zip,
    render_report_html,
)
from app.execution.controller import execute_version
from app.execution.environment_manager import clear_environment_cache
from app.schemas.dtos import (
    Analysis,
    Environment,
    Execution,
    ResourceRef,
    Verification,
    Version,
)
from app.services.orchestrator import Orchestrator
from app.services.storage_service import StorageService, compute_sha256
from docker.errors import DockerException
from tests.conftest import make_ipynb_bytes


def _setup_version_in_storage(
    storage: StorageService,
    nb_bytes: bytes,
    *,
    notebook_id: str = "nb-1",
    version_id: str = "v-1",
    resources: list[tuple[str, str, bytes]] | None = None,
) -> tuple[Version, list[ResourceRef]]:
    nb_key = storage.version_notebook_key(notebook_id, version_id)
    storage.write_bytes_atomic(nb_key, nb_bytes, overwrite=True)
    version = Version(
        version_id=version_id,
        notebook_id=notebook_id,
        parent_version_id=None,
        sha256=compute_sha256(nb_bytes),
        created_at="2026-12-14T00:00:00Z",
    )

    refs: list[ResourceRef] = []
    for file_id, rel_path, data in resources or []:
        fkey = storage.resource_key(notebook_id, file_id)
        storage.write_bytes_atomic(fkey, data, overwrite=True)
        refs.append(
            ResourceRef(
                file_id=file_id,
                relative_path=rel_path,
                storage_key=fkey,
                sha256=compute_sha256(data),
            )
        )
    return version, refs


class _MockRunnerContainer:
    def __init__(self, work_dir: Path, payload: dict[str, Any], exec_nb: nbformat.NotebookNode) -> None:
        self._work_dir = work_dir
        self._payload = payload
        self._exec_nb = exec_nb
        self.attrs = {"State": {"ExitCode": 0, "OOMKilled": False}}

    def start(self) -> None:
        out_dir = self._work_dir / "out"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "result.json").write_text(json.dumps(self._payload), encoding="utf-8")
        (out_dir / "executed.ipynb").write_text(nbformat.writes(self._exec_nb), encoding="utf-8")

    def wait(self, **_kwargs: Any) -> dict[str, int]:
        return {"StatusCode": 0}

    def reload(self) -> None:
        pass

    def logs(self, **_kwargs: Any) -> bytes:
        return b"runner_ok\n"

    def remove(self, **_kwargs: Any) -> None:
        pass


class _MockDockerClient:
    def __init__(self, payload: dict[str, Any], exec_nb: nbformat.NotebookNode) -> None:
        self._payload = payload
        self._exec_nb = exec_nb

        class _Containers:
            def __init__(self_inner) -> None:
                self_inner.create = self._create

        self.containers = _Containers()

    def _create(self, **kwargs: Any) -> _MockRunnerContainer:
        work_host = next(
            Path(host_path)
            for host_path, spec in kwargs["volumes"].items()
            if spec["bind"] == "/work"
        )
        return _MockRunnerContainer(work_host, self._payload, self._exec_nb)


def test_execute_version_fail_closed_cases(
    tmp_path: Path, test_settings: Settings, storage: StorageService, sample_environment: Environment
) -> None:
    clear_environment_cache()
    nb_bytes = make_ipynb_bytes(
        [("code", "print(1)", {"id": "c1"})],
    )
    csv_bytes = b"x\n1\n"
    version, refs = _setup_version_in_storage(
        storage, nb_bytes, resources=[("f1", "data/data.csv", csv_bytes)]
    )

    # 0. Unsafe execution_id -> blocked immediately
    res_id = execute_version(
        version, refs, execution_id="../bad-id", settings=test_settings, storage=storage
    )
    assert res_id.execution.status == "blocked"
    assert "execution_id" in (res_id.execution.error or "")

    # 1. Unknown profile -> blocked immediately
    res_prof = execute_version(
        version, refs, profile="gpu-ml", execution_id="ex-prof", settings=test_settings, storage=storage
    )
    assert res_prof.execution.status == "blocked"
    assert "Unknown sandbox profile" in (res_prof.execution.error or "")

    # 2. Missing notebook -> blocked
    missing_ver = version.model_copy(update={"version_id": "v-missing"})
    res_missing = execute_version(
        missing_ver, refs, execution_id="ex-miss", settings=test_settings, storage=storage
    )
    assert res_missing.execution.status == "blocked"

    # 3. Notebook SHA-256 mismatch -> blocked
    tampered_ver = version.model_copy(update={"sha256": "0" * 64})
    res_sha = execute_version(
        tampered_ver, refs, execution_id="ex-sha", settings=test_settings, storage=storage
    )
    assert res_sha.execution.status == "blocked"
    assert "SHA-256 mismatch" in (res_sha.execution.error or "")

    # 4. Docker unavailable -> blocked (never runs code on host)
    with patch("app.execution.environment_manager.docker.from_env", side_effect=DockerException("no docker")):
        res_nodock = execute_version(
            version, refs, execution_id="ex-nodock", settings=test_settings, storage=storage
        )
    assert res_nodock.execution.status == "blocked"
    assert res_nodock.execution.total_code_cells == 1
    assert res_nodock.execution.completed_code_cells == 0
    assert res_nodock.executed_notebook_artifact_path is None

    # 5. Resource SHA-256 mismatch / traversal -> blocked
    with patch("app.execution.controller.get_environment", return_value=sample_environment):
        bad_hash_refs = [refs[0].model_copy(update={"sha256": "f" * 64})]
        res_rsha = execute_version(
            version, bad_hash_refs, execution_id="ex-rsha", settings=test_settings, storage=storage
        )
        assert res_rsha.execution.status == "blocked"
        assert "SHA-256 mismatch" in (res_rsha.execution.error or "")

        traversal_refs = [refs[0].model_copy(update={"relative_path": "../evil.csv"})]
        res_trav = execute_version(
            version, traversal_refs, execution_id="ex-trav", settings=test_settings, storage=storage
        )
        assert res_trav.execution.status == "blocked"


def test_execute_version_persists_through_orchestrator_and_report_zip(
    tmp_path: Path,
    test_settings: Settings,
    repo: Repository,
    storage: StorageService,
    sample_environment: Environment,
) -> None:
    nb_bytes = make_ipynb_bytes(
        [
            ("markdown", "# Title", {"id": "m1"}),
            ("code", "import pandas as pd\ndf = pd.read_csv('data/data.csv')\nprint(len(df))", {"id": "c1"}),
        ]
    )
    csv_bytes = b"val\n1\n2\n"
    parsed = parse_notebook_bytes(nb_bytes)
    nb_dto = repo.create_notebook(
        metadata={
            "notebook_id": "nb-1",
            "filename": "exp.ipynb",
            "total_cells": parsed.total_cells,
            "code_cells": parsed.code_cells,
            "markdown_cells": parsed.markdown_cells,
        },
        original_version={
            "version_id": "v-1",
            "storage_key": storage.version_notebook_key("nb-1", "v-1"),
            "sha256": compute_sha256(nb_bytes),
            "cells": parsed.cells,
        },
        files=[],
    )
    version, refs = _setup_version_in_storage(
        storage, nb_bytes, notebook_id=nb_dto.notebook_id, version_id="v-1", resources=[("f1", "data/data.csv", csv_bytes)]
    )

    exec_nb = nbformat.reads(nb_bytes.decode("utf-8"), as_version=4)
    runner_payload = {
        "schema_version": "1.0",
        "status": "passed",
        "duration_ms": 140,
        "total_code_cells": 1,
        "completed_code_cells": 1,
        "failed_cell_index": None,
        "failed_cell_id": None,
        "error": None,
        "cells": [
            {
                "cell_index": 1,
                "cell_id": "c1",
                "status": "passed",
                "duration_ms": 140,
                "error": None,
                "output_excerpt": "2",
            }
        ],
    }
    mock_client = _MockDockerClient(runner_payload, exec_nb)
    staging_root = tmp_path / "artifact_staging"

    def _exec_fn(ver: Version, files: list[ResourceRef], profile: str = "cpu-ml", execution_id: str | None = None):
        with patch("app.execution.controller.get_environment", return_value=sample_environment):
            return execute_version(
                ver,
                files,
                profile=profile,
                execution_id=execution_id,
                settings=test_settings,
                storage=storage,
                docker_client=mock_client,
                staging_root=staging_root,
            )

    orch = Orchestrator(
        test_settings,
        repo,
        storage,
        get_environment_fn=lambda _p: sample_environment,
        execute_version_fn=_exec_fn,
    )

    saved_exec: Execution = orch._run_execution_and_persist(
        nb_dto.notebook_id, version, parsed.cells, refs
    )
    assert saved_exec.status == "passed"
    assert saved_exec.completed_code_cells == 1
    assert saved_exec.environment is not None
    assert saved_exec.environment.resource_hashes == {"data/data.csv": refs[0].sha256}

    _, _, out_key, logs_key = repo.get_execution_with_meta(saved_exec.execution_id)
    assert out_key is not None
    assert logs_key is not None
    logs_bytes = storage.read_bytes(logs_key)
    assert json.loads(logs_bytes)["status"] == "passed"

    verification = Verification(
        version_id=version.version_id,
        execution_id=saved_exec.execution_id,
        baseline_execution_id=None,
        execution_reproducibility="passed",
        scientific_result_reproducibility="not_tested",
        checks=[],
    )
    analysis = Analysis(
        analysis_id="an-1",
        version_id=version.version_id,
        baseline_execution_id=None,
        ai_status="skipped",
        warnings=[],
    )
    report = build_report(nb_dto, analysis, saved_exec, verification)
    zip_bytes = build_report_package_zip(
        notebook_filename=nb_dto.filename,
        version_notebook_bytes=storage.read_bytes(out_key),
        report=report,
        report_html=render_report_html(report),
        logs_bytes=logs_bytes,
    )
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        assert "logs/execution_logs.json" in zf.namelist()


def test_execute_version_nbformat_44_without_cell_ids_persists_in_sqlite(
    tmp_path: Path,
    test_settings: Settings,
    repo: Repository,
    storage: StorageService,
    sample_environment: Environment,
) -> None:
    nb_bytes = make_ipynb_bytes(
        [
            ("code", "a = 1", None),
            ("code", "print(a)", None),
        ],
        nbformat_version=4,
    )
    # Strip cell IDs to simulate nbformat <= 4.4 uploads
    raw_obj = json.loads(nb_bytes.decode("utf-8"))
    raw_obj["nbformat_minor"] = 4
    for cell in raw_obj["cells"]:
        cell.pop("id", None)
    nb_44_bytes = json.dumps(raw_obj).encode("utf-8")

    parsed = parse_notebook_bytes(nb_44_bytes)
    repo.create_notebook(
        metadata={
            "notebook_id": "nb-44",
            "filename": "legacy.ipynb",
            "total_cells": parsed.total_cells,
            "code_cells": parsed.code_cells,
            "markdown_cells": parsed.markdown_cells,
        },
        original_version={
            "version_id": "v-44",
            "storage_key": storage.version_notebook_key("nb-44", "v-44"),
            "sha256": compute_sha256(nb_44_bytes),
            "cells": parsed.cells,
        },
        files=[],
    )
    version, refs = _setup_version_in_storage(
        storage, nb_44_bytes, notebook_id="nb-44", version_id="v-44"
    )

    exec_nb = nbformat.reads(nb_44_bytes.decode("utf-8"), as_version=4)
    runner_payload = {
        "schema_version": "1.0",
        "status": "passed",
        "duration_ms": 90,
        "total_code_cells": 2,
        "completed_code_cells": 2,
        "failed_cell_index": None,
        "failed_cell_id": None,
        "error": None,
        "cells": [
            {"cell_index": 0, "cell_id": None, "status": "passed", "duration_ms": 40, "error": None, "output_excerpt": None},
            {"cell_index": 1, "cell_id": None, "status": "passed", "duration_ms": 50, "error": None, "output_excerpt": "1"},
        ],
    }
    mock_client = _MockDockerClient(runner_payload, exec_nb)

    with patch("app.execution.controller.get_environment", return_value=sample_environment):
        ctrl_res = execute_version(
            version,
            refs,
            execution_id="ex-44",
            settings=test_settings,
            storage=storage,
            docker_client=mock_client,
            staging_root=tmp_path / "staging",
        )

    assert ctrl_res.execution.status == "passed"
    assert [c.cell_id for c in ctrl_res.execution.cells] == ["cell-0", "cell-1"]
    saved = repo.save_execution(ctrl_res.execution)
    assert saved.completed_code_cells == 2

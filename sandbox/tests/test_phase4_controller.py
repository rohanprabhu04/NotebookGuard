"""Phase 4 Docker integration tests: end-to-end execute_version() controller + collector."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings
from app.database.db import Database
from app.database.repository import Repository
from app.engines.parser import parse_notebook_bytes
from app.execution.controller import execute_version
from app.execution.environment_manager import clear_environment_cache
from app.schemas.dtos import ResourceRef, Version
from app.services.storage_service import StorageService, compute_sha256

BENCHMARKS_DIR = REPO_ROOT / "benchmarks"
NOTEBOOKS_DIR = BENCHMARKS_DIR / "notebooks"
GROUND_TRUTH_DIR = BENCHMARKS_DIR / "ground_truth"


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


def _prepare_fixture(
    storage: StorageService,
    fixture_id: str,
    *,
    nb_override_bytes: bytes | None = None,
    notebook_id: str = "nb-test",
    version_id: str = "v-test",
) -> tuple[Version, list[ResourceRef], dict]:
    gt = json.loads((GROUND_TRUTH_DIR / f"{fixture_id}.json").read_text(encoding="utf-8"))
    nb_bytes = nb_override_bytes or (NOTEBOOKS_DIR / f"{fixture_id}.ipynb").read_bytes()
    storage.write_bytes_atomic(
        storage.version_notebook_key(notebook_id, version_id), nb_bytes, overwrite=True
    )
    version = Version(
        version_id=version_id,
        notebook_id=notebook_id,
        parent_version_id=None,
        sha256=compute_sha256(nb_bytes),
        created_at="2026-12-14T00:00:00Z",
    )

    refs: list[ResourceRef] = []
    for idx, sf in enumerate(gt["supporting_files"]):
        data = (REPO_ROOT / sf["source_path"]).read_bytes()
        fid = f"file-{idx}"
        fkey = storage.resource_key(notebook_id, fid)
        storage.write_bytes_atomic(fkey, data, overwrite=True)
        refs.append(
            ResourceRef(
                file_id=fid,
                relative_path=sf["staged_relative_path"],
                storage_key=fkey,
                sha256=compute_sha256(data),
            )
        )
    return version, refs, gt


@pytest.mark.docker
@pytest.mark.parametrize(
    "fixture_id",
    [
        "01_working",
        "02_undefined_variable",
        "03_wrong_order",
        "04_hardcoded_path",
        "05_missing_dependency",
    ],
)
def test_execute_version_live_docker_matches_ground_truth(tmp_path: Path, fixture_id: str) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    clear_environment_cache()
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'nbg.db').as_posix()}",
        storage_root=tmp_path / "storage",
        sandbox_image="notebookguard-sandbox:dev",
        cell_timeout_seconds=30,
        run_timeout_seconds=90,
    )
    storage = StorageService(settings.storage_root)
    version, refs, gt = _prepare_fixture(storage, fixture_id)

    ctrl_res = execute_version(
        version,
        refs,
        profile="cpu-ml",
        execution_id=f"ex-{fixture_id}",
        settings=settings,
        storage=storage,
        staging_root=tmp_path / "staging",
    )

    expected = gt["expected_baseline_execution"]
    ex = ctrl_res.execution
    assert ex.status == expected["status"]
    assert ex.total_code_cells == expected["total_code_cells"]
    assert ex.completed_code_cells == expected["completed_code_cells"]
    assert ex.failed_cell_id == expected["failed_cell_id"]
    assert ex.environment is not None
    assert ex.environment.network_enabled is False
    assert set(ex.environment.resource_hashes) == {r.relative_path for r in refs}
    assert ctrl_res.executed_notebook_artifact_path is not None
    assert Path(ctrl_res.executed_notebook_artifact_path).is_file()
    assert ctrl_res.logs_artifact_path is not None
    assert Path(ctrl_res.logs_artifact_path).is_file()


@pytest.mark.docker
def test_execute_version_live_repaired_hardcoded_path_and_legacy_nbformat(tmp_path: Path) -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    clear_environment_cache()
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'nbg.db').as_posix()}",
        storage_root=tmp_path / "storage",
        sandbox_image="notebookguard-sandbox:dev",
        cell_timeout_seconds=30,
        run_timeout_seconds=90,
    )
    db = Database(settings.database_url)
    db.init_db()
    repo = Repository(db)
    storage = StorageService(settings.storage_root)

    # 1. Repaired 04_hardcoded_path passes end-to-end
    orig_text = (NOTEBOOKS_DIR / "04_hardcoded_path.ipynb").read_text(encoding="utf-8")
    repaired_bytes = orig_text.replace("C:/Users/Alice/Documents/data.csv", "data/data.csv").encode(
        "utf-8"
    )
    version, refs, _ = _prepare_fixture(
        storage,
        "04_hardcoded_path",
        nb_override_bytes=repaired_bytes,
        notebook_id="nb-rep",
        version_id="v-rep",
    )
    ctrl_res = execute_version(
        version,
        refs,
        execution_id="ex-rep",
        settings=settings,
        storage=storage,
        staging_root=tmp_path / "staging",
    )
    assert ctrl_res.execution.status == "passed"
    assert ctrl_res.execution.completed_code_cells == 2

    # 2. Legacy nbformat 4.4 notebook without cell IDs executes and persists in SQLite
    raw_obj = json.loads((NOTEBOOKS_DIR / "01_working.ipynb").read_text(encoding="utf-8"))
    raw_obj["nbformat_minor"] = 4
    for cell in raw_obj["cells"]:
        cell.pop("id", None)
    legacy_bytes = json.dumps(raw_obj).encode("utf-8")

    parsed = parse_notebook_bytes(legacy_bytes)
    repo.create_notebook(
        metadata={
            "notebook_id": "nb-leg",
            "filename": "legacy.ipynb",
            "total_cells": parsed.total_cells,
            "code_cells": parsed.code_cells,
            "markdown_cells": parsed.markdown_cells,
        },
        original_version={
            "version_id": "v-leg",
            "storage_key": storage.version_notebook_key("nb-leg", "v-leg"),
            "sha256": compute_sha256(legacy_bytes),
            "cells": parsed.cells,
        },
        files=[],
    )
    leg_ver, leg_refs, _ = _prepare_fixture(
        storage,
        "01_working",
        nb_override_bytes=legacy_bytes,
        notebook_id="nb-leg",
        version_id="v-leg",
    )
    leg_res = execute_version(
        leg_ver,
        leg_refs,
        execution_id="ex-leg",
        settings=settings,
        storage=storage,
        staging_root=tmp_path / "staging",
    )
    assert leg_res.execution.status == "passed"
    saved = repo.save_execution(leg_res.execution)
    assert saved.completed_code_cells == saved.total_code_cells

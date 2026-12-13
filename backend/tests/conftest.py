"""Shared pytest fixtures for mocked unit tests and temporary SQLite/storage paths."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import nbformat
import pytest

from app import create_app
from app.config import Settings
from app.database.db import Database
from app.database.repository import Repository
from app.schemas.dtos import Environment
from app.services.orchestrator import Orchestrator
from app.services.storage_service import StorageService
from app.workers.job_worker import JobWorker


def make_ipynb_bytes(
    cells: list[tuple[str, str, dict[str, Any] | None]],
    *,
    language: str = "python",
    nbformat_version: int = 4,
) -> bytes:
    """Build an in-memory .ipynb byte payload from (cell_type, source, extra) tuples."""
    nb = nbformat.v4.new_notebook(
        metadata={
            "kernelspec": {
                "display_name": "Python 3",
                "language": language,
                "name": "python3" if language == "python" else language,
            },
            "language_info": {"name": language},
        }
    )
    nb_cells = []
    for ctype, source, extra in cells:
        if ctype == "code":
            c = nbformat.v4.new_code_cell(source=source)
        elif ctype == "markdown":
            c = nbformat.v4.new_markdown_cell(source=source)
        else:
            c = nbformat.v4.new_raw_cell(source=source)
        if extra:
            for k, v in extra.items():
                if k == "outputs" and isinstance(v, list):
                    c[k] = [nbformat.from_dict(item) for item in v]
                else:
                    c[k] = v
        nb_cells.append(c)
    nb["cells"] = nb_cells
    data = json.loads(nbformat.writes(nb))
    data["nbformat"] = nbformat_version
    return json.dumps(data).encode("utf-8")


@pytest.fixture()
def sample_environment() -> Environment:
    return Environment(
        image_id="sha256:test-sandbox-image",
        python_version="3.11.9",
        platform="linux/amd64",
        packages={
            "numpy": "1.26.4",
            "pandas": "2.2.2",
            "scikit-learn": "1.4.2",
            "scipy": "1.13.0",
            "matplotlib": "3.8.4",
            "seaborn": "0.13.2",
            "joblib": "1.4.0",
            "pillow": "10.3.0",
        },
        network_enabled=False,
        resource_hashes={},
    )


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    db_path = tmp_path / "test_notebookguard.db"
    storage_path = tmp_path / "storage"
    return Settings(
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_root=storage_path,
        cors_origin="http://localhost:5173",
        max_upload_mb=5,
        max_notebook_mb=2,
        max_cells=50,
        max_ai_repair_rounds=2,
        agnes_api_key="",
        agnes_model="",
        agnes_api_base_url="",
        worker_poll_interval_seconds=0.05,
    )


@pytest.fixture()
def db(test_settings: Settings) -> Database:
    database = Database(test_settings.database_url)
    database.init_db()
    return database


@pytest.fixture()
def repo(db: Database) -> Repository:
    return Repository(db)


@pytest.fixture()
def storage(test_settings: Settings) -> StorageService:
    return StorageService(test_settings.storage_root)


@pytest.fixture()
def make_test_env(test_settings: Settings, db: Database, repo: Repository, storage: StorageService):
    """Factory creating isolated Flask app + Orchestrator + JobWorker with injected stubs."""

    def _build(**orch_kwargs: Any):
        orch = Orchestrator(test_settings, repo, storage, **orch_kwargs)
        app = create_app(test_settings, orchestrator=orch)
        app.config["TESTING"] = True
        worker = JobWorker(test_settings, repo, orch)
        return app, app.test_client(), worker, repo, storage

    return _build

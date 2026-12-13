"""NotebookGuard Flask application package (Owner: Member 2)."""

from __future__ import annotations

from flask import Flask
from flask_cors import CORS

from app.config import Settings
from app.database.db import Database
from app.database.repository import Repository
from app.routes import register_api_v1
from app.services.notebook_service import NotebookService
from app.services.orchestrator import Orchestrator
from app.services.repair_service import RepairService
from app.services.report_service import ReportService
from app.services.storage_service import StorageService

from typing import TYPE_CHECKING

def create_app(
    settings: Settings | None = None,
    *,
    orchestrator: Orchestrator | None = None,
) -> Flask:
    """Create and configure the NotebookGuard Flask application."""
    cfg = settings or Settings.from_env()
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = cfg.max_upload_mb * 1024 * 1024

    CORS(
        app,
        resources={r"/api/v1/*": {"origins": cfg.cors_origin}},
        supports_credentials=False,
    )

    db = Database(cfg.database_url)
    db.init_db()
    repo = Repository(db)
    storage = StorageService(cfg.storage_root)

    orch = orchestrator or Orchestrator(cfg, repo, storage)
    notebook_service = NotebookService(cfg, repo, storage)
    repair_service = RepairService(repo, storage)
    report_service = ReportService(repo, storage, orch)

    app.extensions["notebookguard"] = {
        "settings": cfg,
        "db": db,
        "repo": repo,
        "storage": storage,
        "orchestrator": orch,
        "notebook_service": notebook_service,
        "repair_service": repair_service,
        "report_service": report_service,
    }

    register_api_v1(app)
    return app

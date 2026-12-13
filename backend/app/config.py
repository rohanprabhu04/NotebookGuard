"""Backend configuration loaded from environment variables (Owner: Member 2)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


def _resolve_storage_root(raw: str) -> Path:
    p = Path(raw)
    if not p.is_absolute():
        p = BACKEND_DIR / p
    return p.resolve()


def _resolve_database_url(raw: str) -> str:
    if raw.startswith("sqlite:///") and raw != "sqlite:///:memory:":
        db_part = raw[len("sqlite:///") :]
        db_path = Path(db_part)
        if not db_path.is_absolute():
            db_path = (BACKEND_DIR / db_path).resolve()
            return f"sqlite:///{db_path.as_posix()}"
    return raw


@dataclass(frozen=True)
class Settings:
    database_url: str = _resolve_database_url(
        os.getenv("DATABASE_URL", "sqlite:///notebookguard.db")
    )
    storage_root: Path = _resolve_storage_root(os.getenv("STORAGE_ROOT", "./storage"))
    cors_origin: str = os.getenv("CORS_ORIGIN", "http://localhost:5173")

    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "50"))
    max_notebook_mb: int = int(os.getenv("MAX_NOTEBOOK_MB", "5"))
    max_cells: int = int(os.getenv("MAX_CELLS", "200"))

    sandbox_image: str = os.getenv("SANDBOX_IMAGE", "notebookguard-sandbox:dev")
    sandbox_memory: str = os.getenv("SANDBOX_MEMORY", "2g")
    sandbox_cpus: float = float(os.getenv("SANDBOX_CPUS", "2"))
    sandbox_pids: int = int(os.getenv("SANDBOX_PIDS", "128"))
    cell_timeout_seconds: int = int(os.getenv("CELL_TIMEOUT_SECONDS", "60"))
    run_timeout_seconds: int = int(os.getenv("RUN_TIMEOUT_SECONDS", "180"))
    max_ai_repair_rounds: int = int(os.getenv("MAX_AI_REPAIR_ROUNDS", "2"))

    agnes_api_key: str = os.getenv("AGNES_API_KEY", "")
    agnes_model: str = os.getenv("AGNES_MODEL", "")
    agnes_api_base_url: str = os.getenv("AGNES_API_BASE_URL", "")

    worker_poll_interval_seconds: float = float(
        os.getenv("WORKER_POLL_INTERVAL_SECONDS", "0.5")
    )

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv(BACKEND_DIR / ".env", override=False)
        return cls(
            database_url=_resolve_database_url(
                os.getenv("DATABASE_URL", "sqlite:///notebookguard.db")
            ),
            storage_root=_resolve_storage_root(os.getenv("STORAGE_ROOT", "./storage")),
            cors_origin=os.getenv("CORS_ORIGIN", "http://localhost:5173"),
            max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "50")),
            max_notebook_mb=int(os.getenv("MAX_NOTEBOOK_MB", "5")),
            max_cells=int(os.getenv("MAX_CELLS", "200")),
            sandbox_image=os.getenv("SANDBOX_IMAGE", "notebookguard-sandbox:dev"),
            sandbox_memory=os.getenv("SANDBOX_MEMORY", "2g"),
            sandbox_cpus=float(os.getenv("SANDBOX_CPUS", "2")),
            sandbox_pids=int(os.getenv("SANDBOX_PIDS", "128")),
            cell_timeout_seconds=int(os.getenv("CELL_TIMEOUT_SECONDS", "60")),
            run_timeout_seconds=int(os.getenv("RUN_TIMEOUT_SECONDS", "180")),
            max_ai_repair_rounds=int(os.getenv("MAX_AI_REPAIR_ROUNDS", "2")),
            agnes_api_key=os.getenv("AGNES_API_KEY", ""),
            agnes_model=os.getenv("AGNES_MODEL", ""),
            agnes_api_base_url=os.getenv("AGNES_API_BASE_URL", ""),
            worker_poll_interval_seconds=float(
                os.getenv("WORKER_POLL_INTERVAL_SECONDS", "0.5")
            ),
        )

    @property
    def ai_configured(self) -> bool:
        return bool(self.agnes_api_key.strip() and self.agnes_model.strip())

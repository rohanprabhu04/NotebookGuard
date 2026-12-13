"""Backend configuration loaded from environment variables (Owner: Member 2)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///notebookguard.db")
    storage_root: Path = Path(os.getenv("STORAGE_ROOT", "./storage")).resolve()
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

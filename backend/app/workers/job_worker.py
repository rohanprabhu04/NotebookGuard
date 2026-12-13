"""Single persistent local worker polling queued jobs (Owner: Member 2)."""

from __future__ import annotations

import logging
import threading
import time

from app.config import Settings
from app.database.db import Database
from app.database.repository import Repository, RepositoryError
from app.services.orchestrator import Orchestrator
from app.services.storage_service import StorageService

logger = logging.getLogger(__name__)


class JobWorker:
    """Claims queued jobs atomically, executes them outside long DB transactions, and persists results."""

    def __init__(
        self,
        settings: Settings,
        repo: Repository,
        orchestrator: Orchestrator,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.orchestrator = orchestrator

    def startup_recovery(self) -> int:
        recovered = self.repo.recover_stale_jobs()
        if recovered:
            logger.warning("Recovered %d stale running job(s) as failed.", recovered)
        return recovered

    def process_one_job(self) -> bool:
        claimed = self.repo.claim_next_job()
        if claimed is None:
            return False

        job, notebook_id, version_id, kind, request_dict = claimed
        try:
            if kind == "analyze":
                result = self.orchestrator.run_analyze_job(
                    job.job_id, notebook_id, version_id, request_dict
                )
            elif kind == "execute":
                result = self.orchestrator.run_execute_job(
                    job.job_id, notebook_id, version_id, request_dict
                )
            elif kind == "reanalyze":
                result = self.orchestrator.run_reanalyze_job(
                    job.job_id, notebook_id, version_id, request_dict
                )
            else:
                raise RepositoryError("INVALID_REQUEST", f"Unknown job kind '{kind}'.")

            self.repo.update_job(
                job.job_id,
                status="completed",
                stage="completed",
                result=result,
            )
        except RepositoryError as exc:
            logger.exception("Job %s failed with domain error %s", job.job_id, exc.code)
            self.repo.update_job(
                job.job_id,
                status="failed",
                stage="failed",
                error={"code": exc.code, "message": exc.message},
            )
        except Exception as exc:
            logger.exception("Job %s failed with unexpected error", job.job_id)
            self.repo.update_job(
                job.job_id,
                status="failed",
                stage="failed",
                error={"code": "INTERNAL_ERROR", "message": str(exc)},
            )
        return True


def run_worker_loop(
    settings: Settings | None = None,
    stop_event: threading.Event | None = None,
) -> None:
    """Recover stale running jobs on startup and claim/process queued jobs."""
    cfg = settings or Settings.from_env()
    db = Database(cfg.database_url)
    db.init_db()
    repo = Repository(db)
    storage = StorageService(cfg.storage_root)
    orchestrator = Orchestrator(cfg, repo, storage)
    worker = JobWorker(cfg, repo, orchestrator)

    worker.startup_recovery()
    logger.info("NotebookGuard job worker started (poll=%.2fs).", cfg.worker_poll_interval_seconds)

    while stop_event is None or not stop_event.is_set():
        processed = worker.process_one_job()
        if not processed:
            time.sleep(cfg.worker_poll_interval_seconds)

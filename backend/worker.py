"""Persistent local job worker entry point (Owner: Member 2)."""

from app.workers.job_worker import run_worker_loop

if __name__ == "__main__":
    run_worker_loop()

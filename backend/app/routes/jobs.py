"""GET /api/v1/jobs/<job_id> route (Owner: Member 2)."""

from __future__ import annotations

from flask import Blueprint

from app.routes import get_services, success_response

bp = Blueprint("jobs", __name__, url_prefix="/jobs")


@bp.get("/<job_id>")
def get_job(job_id: str):
    repo = get_services()["repo"]
    job = repo.get_job(job_id)
    return success_response(job, 200)

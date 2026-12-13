"""GET /api/v1/executions/<execution_id> route (Owner: Member 2)."""

from __future__ import annotations

from flask import Blueprint

from app.routes import get_services, success_response

bp = Blueprint("executions", __name__, url_prefix="/executions")


@bp.get("/<execution_id>")
def get_execution(execution_id: str):
    repo = get_services()["repo"]
    execution = repo.get_execution(execution_id)
    return success_response(execution, 200)

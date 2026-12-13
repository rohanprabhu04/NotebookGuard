"""GET /api/v1/health route (Owner: Member 2)."""

from __future__ import annotations

from flask import Blueprint

from app.routes import get_services, success_response

bp = Blueprint("health", __name__)


@bp.get("/health")
def get_health():
    orchestrator = get_services()["orchestrator"]
    data = orchestrator.check_health()
    return success_response(data, 200)

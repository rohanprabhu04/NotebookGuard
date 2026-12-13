"""PATCH /api/v1/repairs/<repair_id> route (Owner: Member 2)."""

from __future__ import annotations

from flask import Blueprint

from app.routes import get_services, parse_json_body, success_response
from app.schemas.dtos import ReviewRepairRequest

bp = Blueprint("repairs", __name__, url_prefix="/repairs")


@bp.patch("/<repair_id>")
def review_repair(repair_id: str):
    req = parse_json_body(ReviewRepairRequest)
    repair_svc = get_services()["repair_service"]
    updated = repair_svc.review_repair(repair_id, req)
    return success_response(updated, 200)

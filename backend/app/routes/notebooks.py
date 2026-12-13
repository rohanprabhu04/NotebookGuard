"""Notebook upload, cells, analyze, apply-repairs, execute, reanalyze, verification, report, history, download routes (Owner: Member 2)."""

from __future__ import annotations

import io
from flask import Blueprint, request, send_file

from app.routes import (
    get_services,
    parse_json_body,
    require_query_param,
    success_response,
)
from app.schemas.dtos import (
    AnalyzeRequest,
    ApplyRepairsRequest,
    ExecuteRequest,
    ReanalyzeRequest,
)
from app.services.notebook_service import ServiceValidationError

bp = Blueprint("notebooks", __name__, url_prefix="/notebooks")


@bp.post("")
def upload_notebook():
    if "notebook" not in request.files:
        raise ServiceValidationError(
            "INVALID_REQUEST", "Multipart field 'notebook' is required.", 400
        )
    nb_file = request.files["notebook"]
    if not nb_file or not nb_file.filename:
        raise ServiceValidationError(
            "INVALID_NOTEBOOK", "Uploaded notebook file has no filename.", 400
        )

    nb_bytes = nb_file.read()
    supporting: list[tuple[str, bytes]] = []
    for f in request.files.getlist("files"):
        if not f or not f.filename:
            continue
        supporting.append((f.filename, f.read()))

    nb_svc = get_services()["notebook_service"]
    notebook = nb_svc.upload_notebook(nb_file.filename, nb_bytes, supporting)
    return success_response(notebook, 201)


@bp.get("")
def list_notebooks():
    nb_svc = get_services()["notebook_service"]
    notebooks = nb_svc.list_notebooks()
    return success_response({"notebooks": [n.model_dump(mode="json") for n in notebooks]}, 200)


@bp.get("/<notebook_id>")
def get_notebook(notebook_id: str):
    nb_svc = get_services()["notebook_service"]
    notebook = nb_svc.get_notebook(notebook_id)
    return success_response(notebook, 200)


@bp.get("/<notebook_id>/cells")
def get_cells(notebook_id: str):
    version_id = require_query_param("version_id")
    nb_svc = get_services()["notebook_service"]
    cells = nb_svc.get_cells(notebook_id, version_id)
    return success_response({"cells": [c.model_dump(mode="json") for c in cells]}, 200)


@bp.post("/<notebook_id>/analyze")
def analyze_notebook(notebook_id: str):
    raw = request.get_json(silent=True)
    if not isinstance(raw, dict):
        raise ServiceValidationError("INVALID_REQUEST", "Request body must be JSON.", 400)
    if not isinstance(raw.get("run_baseline"), bool) or not isinstance(raw.get("allow_ai"), bool):
        raise ServiceValidationError(
            "INVALID_REQUEST",
            "'run_baseline' and 'allow_ai' must be explicit booleans.",
            400,
        )
    req = parse_json_body(AnalyzeRequest)
    orchestrator = get_services()["orchestrator"]
    job = orchestrator.enqueue_analyze(notebook_id, req)
    return success_response(job, 202)


@bp.get("/<notebook_id>/analysis")
def get_analysis(notebook_id: str):
    analysis_id = require_query_param("analysis_id")
    repo = get_services()["repo"]
    analysis, _, _, _ = repo.get_analysis(analysis_id, notebook_id=notebook_id)
    return success_response(analysis, 200)


@bp.get("/<notebook_id>/issues")
def get_issues(notebook_id: str):
    analysis_id = require_query_param("analysis_id")
    repo = get_services()["repo"]
    issues = repo.get_issues(analysis_id, notebook_id=notebook_id)
    return success_response({"issues": [i.model_dump(mode="json") for i in issues]}, 200)


@bp.get("/<notebook_id>/repairs")
def get_repairs(notebook_id: str):
    analysis_id = require_query_param("analysis_id")
    repo = get_services()["repo"]
    repairs = repo.get_repairs(analysis_id, notebook_id=notebook_id)
    return success_response({"repairs": [r.model_dump(mode="json") for r in repairs]}, 200)


@bp.post("/<notebook_id>/apply-repairs")
def apply_repairs(notebook_id: str):
    req = parse_json_body(ApplyRepairsRequest)
    repair_svc = get_services()["repair_service"]
    new_version = repair_svc.apply_repairs(notebook_id, req)
    return success_response(new_version, 201)


@bp.post("/<notebook_id>/execute")
def execute_notebook(notebook_id: str):
    req = parse_json_body(ExecuteRequest)
    orchestrator = get_services()["orchestrator"]
    job = orchestrator.enqueue_execute(notebook_id, req)
    return success_response(job, 202)


@bp.post("/<notebook_id>/reanalyze")
def reanalyze_notebook(notebook_id: str):
    req = parse_json_body(ReanalyzeRequest)
    orchestrator = get_services()["orchestrator"]
    job = orchestrator.enqueue_reanalyze(notebook_id, req)
    return success_response(job, 202)


@bp.get("/<notebook_id>/verification")
def get_verification(notebook_id: str):
    execution_id = require_query_param("execution_id")
    analysis_id = require_query_param("analysis_id")
    report_svc = get_services()["report_service"]
    verif = report_svc.get_verification(notebook_id, execution_id, analysis_id)
    return success_response(verif, 200)


@bp.get("/<notebook_id>/report")
def get_report(notebook_id: str):
    execution_id = require_query_param("execution_id")
    analysis_id = require_query_param("analysis_id")
    report_svc = get_services()["report_service"]
    report = report_svc.get_report(notebook_id, execution_id, analysis_id)
    return success_response(report, 200)


@bp.get("/<notebook_id>/history")
def get_history(notebook_id: str):
    nb_svc = get_services()["notebook_service"]
    hist = nb_svc.get_history(notebook_id)
    return success_response(
        {
            "versions": [v.model_dump(mode="json") for v in hist["versions"]],
            "analyses": [a.model_dump(mode="json") for a in hist["analyses"]],
            "executions": [e.model_dump(mode="json") for e in hist["executions"]],
        },
        200,
    )


@bp.get("/<notebook_id>/download")
def download_artifact(notebook_id: str):
    artifact = require_query_param("artifact")
    version_id = request.args.get("version_id")
    execution_id = request.args.get("execution_id")
    analysis_id = request.args.get("analysis_id")

    report_svc = get_services()["report_service"]
    data, mimetype, filename = report_svc.get_download_artifact(
        notebook_id,
        artifact,
        version_id=version_id,
        execution_id=execution_id,
        analysis_id=analysis_id,
    )
    return send_file(
        io.BytesIO(data),
        mimetype=mimetype,
        as_attachment=True,
        download_name=filename,
    )

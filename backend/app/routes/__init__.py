"""Flask REST API shared helpers, envelope responses, and blueprint registration (Owner: Member 2)."""

from __future__ import annotations

from typing import Any, TypeVar

from flask import Blueprint, Flask, Response, current_app, jsonify, request
from pydantic import BaseModel, ValidationError
from werkzeug.exceptions import RequestEntityTooLarge

from app.database.repository import ConflictError, NotFoundError, RepositoryError
from app.services.notebook_service import ServiceValidationError
from app.services.orchestrator import SandboxUnavailableError
from app.services.storage_service import StorageError

ModelT = TypeVar("ModelT", bound=BaseModel)


def success_response(data: Any, status_code: int = 200) -> tuple[Response, int]:
    """Wrap response data in the canonical API v1 envelope."""
    if isinstance(data, BaseModel):
        payload = data.model_dump(mode="json")
    else:
        payload = data
    return jsonify({"success": True, "data": payload, "error": None}), status_code


def error_response(code: str, message: str, status_code: int) -> tuple[Response, int]:
    """Return canonical error envelope."""
    return (
        jsonify(
            {
                "success": False,
                "data": None,
                "error": {"code": code, "message": message},
            }
        ),
        status_code,
    )


def parse_json_body(model_cls: type[ModelT]) -> ModelT:
    """Parse and strictly validate a JSON request body against a Pydantic DTO."""
    if not request.is_json:
        raise ServiceValidationError(
            "INVALID_REQUEST", "Request body must have Content-Type application/json.", 400
        )
    raw = request.get_json(silent=True)
    if not isinstance(raw, dict):
        raise ServiceValidationError(
            "INVALID_REQUEST", "Request body must be a valid JSON object.", 400
        )
    try:
        return model_cls.model_validate(raw)
    except ValidationError as exc:
        raise ServiceValidationError("INVALID_REQUEST", str(exc), 400) from exc


def require_query_param(name: str) -> str:
    val = request.args.get(name, "").strip()
    if not val:
        raise ServiceValidationError(
            "INVALID_REQUEST", f"Missing required query parameter '{name}'.", 400
        )
    return val


def get_services() -> dict[str, Any]:
    return current_app.extensions["notebookguard"]


def register_api_v1(app: Flask) -> None:
    """Register all /api/v1 routes and canonical error handlers."""
    from app.routes.executions import bp as executions_bp
    from app.routes.health import bp as health_bp
    from app.routes.jobs import bp as jobs_bp
    from app.routes.notebooks import bp as notebooks_bp
    from app.routes.repairs import bp as repairs_bp

    api = Blueprint("api_v1", __name__, url_prefix="/api/v1")
    api.register_blueprint(health_bp)
    api.register_blueprint(notebooks_bp)
    api.register_blueprint(repairs_bp)
    api.register_blueprint(executions_bp)
    api.register_blueprint(jobs_bp)
    app.register_blueprint(api)

    @app.errorhandler(ServiceValidationError)
    def _handle_service_validation(exc: ServiceValidationError):
        return error_response(exc.code, exc.message, exc.status_code)

    @app.errorhandler(NotFoundError)
    def _handle_not_found(exc: NotFoundError):
        return error_response(exc.code, exc.message, 404)

    @app.errorhandler(ConflictError)
    def _handle_conflict(exc: ConflictError):
        status = 400 if exc.code == "INVALID_REQUEST" else 409
        return error_response(exc.code, exc.message, status)

    @app.errorhandler(RepositoryError)
    def _handle_repo_error(exc: RepositoryError):
        return error_response(exc.code, exc.message, 500)

    @app.errorhandler(SandboxUnavailableError)
    def _handle_sandbox_unavailable(exc: SandboxUnavailableError):
        return error_response(exc.code, exc.message, 503)

    @app.errorhandler(StorageError)
    def _handle_storage_error(exc: StorageError):
        return error_response("INVALID_REQUEST", str(exc), 400)

    @app.errorhandler(RequestEntityTooLarge)
    def _handle_too_large(_exc: RequestEntityTooLarge):
        return error_response(
            "UPLOAD_TOO_LARGE", "Uploaded payload exceeds configured maximum size.", 413
        )

    @app.errorhandler(404)
    def _handle_http_404(_exc):
        return error_response("NOT_FOUND", "Endpoint or resource not found.", 404)

    @app.errorhandler(405)
    def _handle_http_405(_exc):
        return error_response("INVALID_REQUEST", "HTTP method not allowed.", 405)

    @app.errorhandler(Exception)
    def _handle_unexpected(exc: Exception):
        app.logger.exception("Unhandled backend error: %s", exc)
        return error_response("INTERNAL_ERROR", "An internal server error occurred.", 500)

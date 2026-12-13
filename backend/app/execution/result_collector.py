"""Untrusted container output validation, sanitization, and collection (Owner: Member 4)."""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import nbformat
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.execution.container_manager import (
    ContainerRunOutcome,
    validate_execution_id,
)
from app.schemas.dtos import (
    CellResult,
    Environment,
    Execution,
    ExecutionControllerResult,
    ExecutionStatus,
)

logger = logging.getLogger(__name__)

MAX_EXECUTED_NOTEBOOK_BYTES = 20 * 1024 * 1024
MAX_RESULT_JSON_BYTES = 5 * 1024 * 1024
MAX_LOGS_JSON_BYTES = 5 * 1024 * 1024
MAX_ERROR_CHARS = 2000
MAX_EXCERPT_CHARS = 1000
MAX_CELL_OUTPUTS = 10
MAX_IMAGE_OUTPUT_BYTES = 256 * 1024
DEFAULT_STAGING_TTL_SECONDS = 3600

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class UntrustedOutputError(ValueError):
    """Raised when container-produced files fail security, size, or schema validation."""


@dataclass(frozen=True)
class ExpectedCodeCell:
    """Host-derived code cell expectation used to cross-check runner output."""

    cell_index: int
    cell_id: str
    has_explicit_id: bool


class _RunnerCellPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cell_index: int = Field(ge=0)
    cell_id: str | None = None
    status: Literal["passed", "failed", "not_run"]
    duration_ms: int | None = Field(default=None, ge=0)
    error: str | None = None
    output_excerpt: str | None = None


class _RunnerResultPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    status: Literal["passed", "failed", "timeout", "error"]
    duration_ms: int = Field(ge=0)
    total_code_cells: int = Field(ge=0)
    completed_code_cells: int = Field(ge=0)
    failed_cell_index: int | None = Field(default=None, ge=0)
    failed_cell_id: str | None = None
    error: str | None = None
    cells: list[_RunnerCellPayload]


def sanitize_text(text: str | None, max_chars: int) -> str | None:
    """Strip ANSI escapes and control characters, bounding text length."""
    if text is None:
        return None
    cleaned = _ANSI_ESCAPE_RE.sub("", text)
    cleaned = _CTRL_CHARS_RE.sub("", cleaned).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_chars:
        suffix = "\n... [truncated]"
        if max_chars <= len(suffix):
            return cleaned[:max_chars]
        return cleaned[: max_chars - len(suffix)] + suffix
    return cleaned


def _default_staging_root() -> Path:
    return Path(tempfile.gettempdir()) / "notebookguard_artifacts"


def cleanup_stale_artifact_staging(
    *,
    staging_root: Path | None = None,
    ttl_seconds: int = DEFAULT_STAGING_TTL_SECONDS,
) -> int:
    """Remove host artifact staging directories older than ``ttl_seconds``."""
    root = Path(staging_root) if staging_root is not None else _default_staging_root()
    if not root.exists() or not root.is_dir():
        return 0
    cutoff = time.time() - max(0, ttl_seconds)
    removed = 0
    for child in root.iterdir():
        if child.is_symlink() or not child.is_dir():
            continue
        try:
            mtime = child.stat().st_mtime
            if mtime <= cutoff:
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
        except OSError as exc:
            logger.debug("Skipping stale staging cleanup for '%s': %s", child, exc)
    return removed


def _validate_output_file(out_dir: Path, filename: str, max_bytes: int) -> Path | None:
    """Validate that an output artifact is a regular non-symlink file inside ``out_dir``."""
    if out_dir.is_symlink() or not out_dir.is_dir():
        raise UntrustedOutputError("Sandbox output directory is invalid or a symlink.")

    out_root = out_dir.resolve()
    candidate = out_dir / filename
    if candidate.is_symlink():
        raise UntrustedOutputError(f"Refusing symlink artifact in sandbox output: {filename}")
    if not candidate.exists():
        return None

    resolved = candidate.resolve()
    if not resolved.is_relative_to(out_root) or resolved.parent != out_root:
        raise UntrustedOutputError(f"Output artifact escapes output directory: {filename}")
    if not resolved.is_file():
        raise UntrustedOutputError(f"Output artifact is not a regular file: {filename}")

    size = resolved.stat().st_size
    if size > max_bytes:
        raise UntrustedOutputError(
            f"Output artifact '{filename}' size ({size} bytes) exceeds limit ({max_bytes} bytes)."
        )
    return resolved


def _flatten_text(val: Any) -> str:
    if isinstance(val, list):
        return "".join(str(x) for x in val)
    if val is None:
        return ""
    return str(val)


def _sanitize_nb_outputs(raw_outputs: Any) -> list[nbformat.NotebookNode]:
    """Strip unsafe MIME types (HTML/SVG/JS) from executed notebook cell outputs."""
    if not isinstance(raw_outputs, list):
        return []
    safe_outputs: list[nbformat.NotebookNode] = []
    for out in raw_outputs[:MAX_CELL_OUTPUTS]:
        if not isinstance(out, dict):
            continue
        otype = out.get("output_type")
        if otype == "stream":
            name = "stderr" if out.get("name") == "stderr" else "stdout"
            txt = sanitize_text(_flatten_text(out.get("text")), 8000) or ""
            safe_outputs.append(
                nbformat.v4.new_output(output_type="stream", name=name, text=txt)
            )
        elif otype in ("execute_result", "display_data"):
            data = out.get("data")
            if not isinstance(data, dict):
                continue
            safe_data: dict[str, str] = {}
            if "text/plain" in data:
                plain = sanitize_text(_flatten_text(data["text/plain"]), 8000)
                if plain is not None:
                    safe_data["text/plain"] = plain
            for mime in ("image/png", "image/jpeg"):
                if mime in data:
                    raw_b64 = _flatten_text(data[mime]).strip()
                    try:
                        decoded = base64.b64decode(raw_b64, validate=True)
                    except (binascii.Error, ValueError):
                        continue
                    if len(decoded) <= MAX_IMAGE_OUTPUT_BYTES:
                        safe_data[mime] = base64.b64encode(decoded).decode("ascii")
            if safe_data:
                kwargs: dict[str, Any] = {"output_type": otype, "data": safe_data}
                exec_count = out.get("execution_count")
                if (
                    otype == "execute_result"
                    and isinstance(exec_count, int)
                    and not isinstance(exec_count, bool)
                    and exec_count >= 0
                ):
                    kwargs["execution_count"] = exec_count
                safe_outputs.append(nbformat.v4.new_output(**kwargs))
        elif otype == "error":
            tb = out.get("traceback")
            tb_list = (
                [sanitize_text(str(line), MAX_ERROR_CHARS) or "" for line in tb[:12]]
                if isinstance(tb, list)
                else []
            )
            safe_outputs.append(
                nbformat.v4.new_output(
                    output_type="error",
                    ename=(sanitize_text(str(out.get("ename") or "Error"), 200) or "Error"),
                    evalue=(sanitize_text(str(out.get("evalue") or ""), 1000) or ""),
                    traceback=tb_list,
                )
            )
    return safe_outputs


def _sanitize_executed_notebook(nb_path: Path) -> bytes:
    """Validate executed.ipynb via nbformat and strip unsafe output MIME types."""
    raw_bytes = nb_path.read_bytes()
    try:
        nb = nbformat.reads(raw_bytes.decode("utf-8"), as_version=4)
        nbformat.validate(nb)
    except Exception as exc:
        raise UntrustedOutputError(f"Invalid executed notebook artifact: {exc}") from exc

    for cell in nb.cells:
        if cell.get("cell_type") == "code":
            cell["outputs"] = _sanitize_nb_outputs(cell.get("outputs"))
        elif "outputs" in cell:
            cell.pop("outputs", None)

    sanitized_bytes = nbformat.writes(nb).encode("utf-8")
    if len(sanitized_bytes) > MAX_EXECUTED_NOTEBOOK_BYTES:
        raise UntrustedOutputError("Sanitized executed notebook exceeds 20 MB limit.")
    return sanitized_bytes


def _validate_and_map_runner_result(
    payload: _RunnerResultPayload,
    expected_cells: list[ExpectedCodeCell],
) -> tuple[list[CellResult], str | None]:
    """Cross-check runner cell records against host-expected code cells."""
    exp_count = len(expected_cells)
    if payload.total_code_cells != exp_count:
        raise UntrustedOutputError(
            f"Runner reported total_code_cells={payload.total_code_cells}, expected {exp_count}."
        )
    if len(payload.cells) != exp_count:
        raise UntrustedOutputError(
            f"Runner reported {len(payload.cells)} cell entries, expected {exp_count}."
        )

    expected_by_index = {c.cell_index: c for c in expected_cells}
    seen_cell_ids: set[str] = set()
    mapped_cells: list[CellResult] = []
    passed_count = 0
    failed_indices: list[int] = []
    saw_terminal_stop = False

    for exp, got in zip(expected_cells, payload.cells, strict=True):
        if got.cell_index != exp.cell_index:
            raise UntrustedOutputError(
                f"Cell index mismatch: got {got.cell_index}, expected {exp.cell_index}."
            )
        if exp.has_explicit_id and got.cell_id != exp.cell_id:
            raise UntrustedOutputError(
                f"Cell ID mismatch at index {exp.cell_index}: got {got.cell_id!r}, expected {exp.cell_id!r}."
            )
        if not exp.has_explicit_id and got.cell_id not in (None, exp.cell_id):
            raise UntrustedOutputError(
                f"Unexpected cell ID at index {exp.cell_index}: got {got.cell_id!r}."
            )
        if exp.cell_id in seen_cell_ids:
            raise UntrustedOutputError(f"Duplicate cell_id in expected cells: {exp.cell_id!r}")
        seen_cell_ids.add(exp.cell_id)

        if got.status == "passed":
            if saw_terminal_stop:
                raise UntrustedOutputError("Runner reported 'passed' cell after failed/not_run cell.")
            passed_count += 1
        elif got.status == "failed":
            if saw_terminal_stop:
                raise UntrustedOutputError("Runner reported multiple failed or post-stop failed cells.")
            saw_terminal_stop = True
            failed_indices.append(exp.cell_index)
        else:  # not_run
            saw_terminal_stop = True

        mapped_cells.append(
            CellResult(
                cell_id=exp.cell_id,
                status=got.status,
                duration_ms=got.duration_ms,
                error=sanitize_text(got.error, MAX_ERROR_CHARS),
                output_excerpt=sanitize_text(got.output_excerpt, MAX_EXCERPT_CHARS),
            )
        )

    if payload.completed_code_cells != passed_count:
        raise UntrustedOutputError(
            f"Runner reported completed_code_cells={payload.completed_code_cells}, but {passed_count} cells passed."
        )
    if payload.status == "passed" and (passed_count != exp_count or failed_indices):
        raise UntrustedOutputError(
            "Runner claimed status='passed' with incomplete or failed code cells."
        )

    resolved_failed_cell_id: str | None = None
    if payload.failed_cell_index is not None:
        exp_failed = expected_by_index.get(payload.failed_cell_index)
        if exp_failed is None:
            raise UntrustedOutputError(
                f"Runner reported invalid failed_cell_index={payload.failed_cell_index}."
            )
        if exp_failed.has_explicit_id and payload.failed_cell_id not in (None, exp_failed.cell_id):
            raise UntrustedOutputError(
                f"Runner failed_cell_id {payload.failed_cell_id!r} does not match expected {exp_failed.cell_id!r}."
            )
        resolved_failed_cell_id = exp_failed.cell_id
    elif failed_indices:
        resolved_failed_cell_id = expected_by_index[failed_indices[0]].cell_id

    return mapped_cells, resolved_failed_cell_id


def _fallback_not_run_cells(expected_cells: list[ExpectedCodeCell]) -> list[CellResult]:
    return [
        CellResult(
            cell_id=cell.cell_id,
            status="not_run",
            duration_ms=None,
            error=None,
            output_excerpt=None,
        )
        for cell in expected_cells
    ]


def _write_staging_file(path: Path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return str(path.resolve())


def _accept_partial_cells_on_interrupt(
    parsed_payload: _RunnerResultPayload | None,
    mapped_cells: list[CellResult] | None,
    mapped_failed_id: str | None,
    expected_cells: list[ExpectedCodeCell],
) -> tuple[list[CellResult], int, str | None] | None:
    """Use runner cell breakdown on interrupt only if it did not fabricate full 'passed'."""
    if parsed_payload is None or mapped_cells is None:
        return None
    if parsed_payload.status == "passed":
        return None
    passed = sum(1 for c in mapped_cells if c.status == "passed")
    if len(expected_cells) > 0 and passed >= len(expected_cells):
        return None
    failed_cid = mapped_failed_id or next(
        (c.cell_id for c in mapped_cells if c.status in ("failed", "not_run")), None
    )
    return mapped_cells, passed, failed_cid


def collect_execution_outputs(
    *,
    outcome: ContainerRunOutcome,
    out_dir: Path,
    version_id: str,
    expected_cells: list[ExpectedCodeCell],
    environment: Environment,
    run_timeout_seconds: int,
    staging_root: Path | None = None,
) -> ExecutionControllerResult:
    """Validate untrusted sandbox outputs, reconcile with host outcome, and stage artifacts."""
    safe_exec_id = validate_execution_id(outcome.execution_id)
    total_code_cells = len(expected_cells)
    cells: list[CellResult] = _fallback_not_run_cells(expected_cells)
    completed_code_cells = 0
    failed_cell_id: str | None = None
    top_error: str | None = None
    status: ExecutionStatus = "error"
    duration_ms = outcome.duration_ms
    validation_error: str | None = None

    parsed_payload: _RunnerResultPayload | None = None
    mapped_cells: list[CellResult] | None = None
    mapped_failed_id: str | None = None

    try:
        result_path = _validate_output_file(out_dir, "result.json", MAX_RESULT_JSON_BYTES)
        if result_path is not None:
            raw_text = result_path.read_text(encoding="utf-8")
            parsed_payload = _RunnerResultPayload.model_validate(json.loads(raw_text))
            mapped_cells, mapped_failed_id = _validate_and_map_runner_result(
                parsed_payload, expected_cells
            )
    except (UntrustedOutputError, UnicodeDecodeError, json.JSONDecodeError, ValidationError, OSError) as exc:
        validation_error = f"Invalid sandbox result.json: {exc}"
        parsed_payload = None
        mapped_cells = None
        mapped_failed_id = None

    sanitized_nb_bytes: bytes | None = None
    try:
        nb_path = _validate_output_file(out_dir, "executed.ipynb", MAX_EXECUTED_NOTEBOOK_BYTES)
        if nb_path is not None:
            sanitized_nb_bytes = _sanitize_executed_notebook(nb_path)
    except (UntrustedOutputError, UnicodeDecodeError, OSError) as exc:
        if validation_error is None:
            validation_error = f"Invalid sandbox executed.ipynb: {exc}"
        sanitized_nb_bytes = None

    # Reconcile host-observed container lifecycle signals against runner JSON.
    if outcome.timed_out:
        status = "timeout"
        partial = _accept_partial_cells_on_interrupt(
            parsed_payload, mapped_cells, mapped_failed_id, expected_cells
        )
        if partial is not None:
            cells, completed_code_cells, failed_cell_id = partial
        top_error = sanitize_text(
            f"Execution exceeded host wall-clock timeout ({run_timeout_seconds}s).",
            MAX_ERROR_CHARS,
        )
    elif outcome.oom_killed or outcome.exit_code == 137:
        status = "failed"
        partial = _accept_partial_cells_on_interrupt(
            parsed_payload, mapped_cells, mapped_failed_id, expected_cells
        )
        if partial is not None:
            cells, completed_code_cells, failed_cell_id = partial
        top_error = sanitize_text(
            "Container terminated due to memory limit (OOMKilled / exit code 137).",
            MAX_ERROR_CHARS,
        )
    elif outcome.exit_code not in (0, None):
        status = "error"
        partial = _accept_partial_cells_on_interrupt(
            parsed_payload, mapped_cells, mapped_failed_id, expected_cells
        )
        if partial is not None and parsed_payload is not None:
            cells, completed_code_cells, failed_cell_id = partial
            top_error = sanitize_text(parsed_payload.error, MAX_ERROR_CHARS)
        if not top_error:
            diag = sanitize_text(outcome.stderr_tail or outcome.stdout_tail, 800)
            msg = f"Sandbox runner exited with code {outcome.exit_code}."
            if diag:
                msg = f"{msg} {diag}"
            top_error = sanitize_text(msg, MAX_ERROR_CHARS)
    elif validation_error is not None or parsed_payload is None or mapped_cells is None:
        status = "error"
        top_error = sanitize_text(
            validation_error or "Sandbox did not produce result.json.",
            MAX_ERROR_CHARS,
        )
    else:
        status = parsed_payload.status
        cells = mapped_cells
        completed_code_cells = sum(1 for c in cells if c.status == "passed")
        failed_cell_id = mapped_failed_id
        top_error = sanitize_text(parsed_payload.error, MAX_ERROR_CHARS)
        duration_ms = parsed_payload.duration_ms

    # Enforce SQLite CHECK invariants defensively on every path.
    completed_code_cells = max(0, min(completed_code_cells, total_code_cells))
    if status == "passed" and (
        completed_code_cells != total_code_cells
        or any(c.status != "passed" for c in cells)
    ):
        status = "error"
        top_error = top_error or "Inconsistent cell completion counts for passed execution."

    execution = Execution(
        execution_id=outcome.execution_id,
        version_id=version_id,
        status=status,
        duration_ms=max(0, duration_ms),
        total_code_cells=total_code_cells,
        completed_code_cells=completed_code_cells,
        failed_cell_id=failed_cell_id,
        error=top_error,
        cells=cells,
        environment=environment,
    )

    root_resolved = (Path(staging_root) if staging_root is not None else _default_staging_root()).resolve()
    stage_base = (root_resolved / safe_exec_id).resolve()
    if not stage_base.is_relative_to(root_resolved) or stage_base.parent != root_resolved:
        raise UntrustedOutputError("Resolved artifact staging directory escapes staging root.")
    nb_artifact_path: str | None = None
    if sanitized_nb_bytes is not None:
        nb_artifact_path = _write_staging_file(stage_base / "executed.ipynb", sanitized_nb_bytes)

    logs_payload = {
        "execution_id": outcome.execution_id,
        "version_id": version_id,
        "status": execution.status,
        "duration_ms": execution.duration_ms,
        "exit_code": outcome.exit_code,
        "timed_out": outcome.timed_out,
        "oom_killed": outcome.oom_killed,
        "total_code_cells": execution.total_code_cells,
        "completed_code_cells": execution.completed_code_cells,
        "failed_cell_id": execution.failed_cell_id,
        "error": execution.error,
        "cells": [c.model_dump() for c in execution.cells],
        "stdout_tail": sanitize_text(outcome.stdout_tail, 4000) or "",
        "stderr_tail": sanitize_text(outcome.stderr_tail, 4000) or "",
    }
    logs_bytes = json.dumps(logs_payload, indent=2).encode("utf-8")
    if len(logs_bytes) > MAX_LOGS_JSON_BYTES:
        logs_payload["stdout_tail"] = ""
        logs_payload["stderr_tail"] = ""
        logs_bytes = json.dumps(logs_payload, indent=2).encode("utf-8")
    logs_artifact_path = _write_staging_file(stage_base / "logs.json", logs_bytes)

    return ExecutionControllerResult(
        execution=execution,
        executed_notebook_artifact_path=nb_artifact_path,
        logs_artifact_path=logs_artifact_path,
    )

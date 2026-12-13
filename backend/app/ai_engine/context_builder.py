"""Context minimization, secret redaction, and token-budgeting for Agnes (Owner: Member 3)."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from pydantic import Field

from app.schemas.dtos import AIContext, Cell, StrictModel

DEFAULT_MAX_CONTEXT_CHARS = 24_000
MAX_ERROR_CHARS = 2_000
MAX_EXCERPT_CHARS = 600
MAX_EMBEDDED_DATA_LINE_CHARS = 4_000

# Patterns indicating unredactable sensitive blocks (skip external AI transfer)
_UNREDACTABLE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
        "Private key block detected in notebook context.",
    ),
    (
        re.compile(r"\bos\.environ\b.*(?:KEY|TOKEN|SECRET|PASSWORD)", re.IGNORECASE),
        "Environment credential exposure detected in notebook context.",
    ),
]

# Patterns that can be safely masked with [REDACTED_SECRET]
_REDACTABLE_SECRET_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"),
    re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(r"(?i)(?:postgres|mysql|mongodb|redis)(?:\+\w+)?://[^:\s'\"]+:[^@\s'\"]+@"),
    re.compile(
        r"(?i)(\b(?:api_key|apikey|secret_key|secret|access_token|auth_token|password|passwd|pwd|private_key)\b\s*[:=]\s*['\"])([^'\"]{4,})(['\"])"
    ),
]

# Sanitize host usernames from local filesystem paths while preserving path shape
_HOST_USER_PATH_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"([A-Za-z]:[/\\]Users[/\\])([^/\\\s'\"]+)"), r"\1<USER>"),
    (re.compile(r"(/Users/)([^/\s'\"]+)"), r"\1<USER>"),
    (re.compile(r"(/home/)([^/\s'\"]+)"), r"\1<USER>"),
]


class PreparedCell(StrictModel):
    cell_id: str
    cell_index: int
    cell_type: str
    source: str
    execution_count: int | None
    truncated: bool = False


class PreparedContext(StrictModel):
    notebook_id: str
    version_id: str
    cells: list[PreparedCell] = Field(default_factory=list)
    omitted_cell_ids: list[str] = Field(default_factory=list)
    static_findings: list[dict[str, Any]] = Field(default_factory=list)
    available_files: list[dict[str, Any]] = Field(default_factory=list)
    environment: dict[str, Any] | None = None
    execution: dict[str, Any] | None = None
    prior_repairs: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    blocked_for_sensitive_data: bool = False
    context_sha256: str = ""


def sanitize_untrusted_text(text: str) -> tuple[str, bool, str | None]:
    """Redact likely secrets and neutralize delimiter escapes; flag unredactable blocks."""
    for pattern, reason in _UNREDACTABLE_PATTERNS:
        if pattern.search(text):
            return "", False, reason

    # Flag suspiciously huge single-line raw data/credential blobs (e.g., pasted CSV/checkpoint)
    for line in text.splitlines():
        if len(line) > MAX_EMBEDDED_DATA_LINE_CHARS:
            return (
                "",
                False,
                "Large single-line raw data or encoded blob detected; skipping external AI transfer.",
            )

    redacted = False
    cleaned = text
    for pattern in _REDACTABLE_SECRET_PATTERNS:
        if pattern.groups == 3:
            new_val, count = pattern.subn(r"\1[REDACTED_SECRET]\3", cleaned)
        else:
            new_val, count = pattern.subn("[REDACTED_SECRET]", cleaned)
        if count > 0:
            redacted = True
            cleaned = new_val

    for path_pattern, replacement in _HOST_USER_PATH_PATTERNS:
        cleaned = path_pattern.sub(replacement, cleaned)

    # Prevent untrusted notebook content from breaking out of XML-style data fences
    cleaned = cleaned.replace("</UNTRUSTED_NOTEBOOK_DATA>", "< /UNTRUSTED_NOTEBOOK_DATA>")
    cleaned = cleaned.replace("<UNTRUSTED_NOTEBOOK_DATA>", "< UNTRUSTED_NOTEBOOK_DATA>")
    return cleaned, redacted, None


def _cell_priority(
    cell: Cell,
    affected_cell_ids: set[str],
    max_affected_index: int,
) -> tuple[int, int]:
    """Lower tuple sorts higher in retention priority."""
    if cell.cell_id in affected_cell_ids:
        return (0, cell.cell_index)
    if cell.cell_type == "code" and (
        "import " in cell.source or "from " in cell.source or cell.cell_index < max_affected_index
    ):
        return (1, cell.cell_index)
    if cell.cell_type == "code":
        return (2, cell.cell_index)
    return (3, cell.cell_index)


def _select_cells_within_budget(
    context: AIContext,
    max_chars: int,
) -> tuple[list[PreparedCell], list[str], bool, str | None]:
    """Sanitize and prioritize cells so prompt stays bounded within model budget."""
    affected_ids: set[str] = {
        issue.cell_id for issue in context.static_findings if issue.cell_id is not None
    }
    if context.execution and context.execution.failed_cell_id:
        affected_ids.add(context.execution.failed_cell_id)
    for repair in context.prior_repairs:
        for op in repair.operations:
            affected_ids.add(op.cell_id)

    max_affected_index = max(
        (c.cell_index for c in context.cells if c.cell_id in affected_ids),
        default=len(context.cells),
    )

    sanitized_cells: list[PreparedCell] = []
    any_redacted = False
    for cell in context.cells:
        cleaned, redacted, block_reason = sanitize_untrusted_text(cell.source)
        if block_reason:
            return [], [c.cell_id for c in context.cells], any_redacted, block_reason
        any_redacted = any_redacted or redacted
        sanitized_cells.append(
            PreparedCell(
                cell_id=cell.cell_id,
                cell_index=cell.cell_index,
                cell_type=cell.cell_type,
                source=cleaned,
                execution_count=cell.execution_count,
            )
        )

    raw_by_id = {c.cell_id: c for c in context.cells}
    ordered_by_priority = sorted(
        sanitized_cells,
        key=lambda pc: _cell_priority(raw_by_id[pc.cell_id], affected_ids, max_affected_index),
    )

    selected: list[PreparedCell] = []
    omitted_ids: list[str] = []
    used_chars = 0

    for pc in ordered_by_priority:
        estimated = len(pc.source) + 80
        if used_chars + estimated <= max_chars:
            selected.append(pc)
            used_chars += estimated
        elif pc.cell_id in affected_ids and used_chars < max_chars:
            remaining = max(120, max_chars - used_chars - 80)
            selected.append(
                pc.model_copy(
                    update={
                        "source": pc.source[:remaining] + "\n# [TRUNCATED FOR CONTEXT BUDGET]",
                        "truncated": True,
                    }
                )
            )
            used_chars = max_chars
        else:
            omitted_ids.append(pc.cell_id)

    selected.sort(key=lambda pc: pc.cell_index)
    return selected, omitted_ids, any_redacted, None


def _sanitize_execution(context: AIContext) -> tuple[dict[str, Any] | None, bool, str | None]:
    if context.execution is None:
        return None, False, None

    ex = context.execution
    err_text = ""
    any_redacted = False
    if ex.error:
        err_text, redacted, block_reason = sanitize_untrusted_text(ex.error[:MAX_ERROR_CHARS])
        if block_reason:
            return None, False, block_reason
        any_redacted = any_redacted or redacted

    cell_summaries: list[dict[str, Any]] = []
    for cr in ex.cells:
        if cr.status == "passed" and not cr.error:
            continue
        cr_err = None
        if cr.error:
            cr_err, r1, block1 = sanitize_untrusted_text(cr.error[:MAX_ERROR_CHARS])
            if block1:
                return None, False, block1
            any_redacted = any_redacted or r1
        cr_out = None
        if cr.output_excerpt and cr.status == "failed":
            cr_out, r2, block2 = sanitize_untrusted_text(cr.output_excerpt[:MAX_EXCERPT_CHARS])
            if block2:
                return None, False, block2
            any_redacted = any_redacted or r2
        cell_summaries.append(
            {
                "cell_id": cr.cell_id,
                "status": cr.status,
                "error": cr_err,
                "output_excerpt": cr_out,
            }
        )

    return (
        {
            "execution_id": ex.execution_id,
            "status": ex.status,
            "total_code_cells": ex.total_code_cells,
            "completed_code_cells": ex.completed_code_cells,
            "failed_cell_id": ex.failed_cell_id,
            "error": err_text or None,
            "cell_outcomes": cell_summaries,
        },
        any_redacted,
        None,
    )


def prepare_context(
    context: AIContext,
    max_context_chars: int = DEFAULT_MAX_CONTEXT_CHARS,
) -> PreparedContext:
    """Build minimized, redacted, bounded context safe for external AI transfer."""
    warnings: list[str] = []

    cell_budget = int(max_context_chars * 0.65)
    cells, omitted_ids, cell_redacted, cell_block = _select_cells_within_budget(context, cell_budget)
    if cell_block:
        return PreparedContext(
            notebook_id=context.notebook_id,
            version_id=context.version_id,
            warnings=[cell_block],
            blocked_for_sensitive_data=True,
        )

    exec_summary, exec_redacted, exec_block = _sanitize_execution(context)
    if exec_block:
        return PreparedContext(
            notebook_id=context.notebook_id,
            version_id=context.version_id,
            warnings=[exec_block],
            blocked_for_sensitive_data=True,
        )

    if cell_redacted or exec_redacted:
        warnings.append("Potential secret material was redacted before external AI transfer.")
    if omitted_ids:
        warnings.append(
            f"Context truncated for token budget: {len(omitted_ids)} cell(s) omitted ({', '.join(omitted_ids)})."
        )

    findings = [
        {
            "issue_id": i.issue_id,
            "category": i.category,
            "cell_id": i.cell_id,
            "cell_index": i.cell_index,
            "severity": i.severity,
            "status": i.status,
            "source": i.source,
            "message": sanitize_untrusted_text(i.message)[0],
            "evidence": [sanitize_untrusted_text(e)[0] for e in i.evidence[:5]],
        }
        for i in context.static_findings
    ]

    # Never send raw datasets or host paths — only staged relative path and byte size
    files = [
        {"relative_path": f.relative_path, "size_bytes": f.size_bytes}
        for f in context.available_files
    ]

    env = None
    if context.environment is not None:
        env = {
            "python_version": context.environment.python_version,
            "platform": context.environment.platform,
            "network_enabled": context.environment.network_enabled,
            "packages": context.environment.packages,
        }

    repairs = [
        {
            "repair_id": r.repair_id,
            "issue_id": r.issue_id,
            "decision": r.decision,
            "explanation": sanitize_untrusted_text(r.explanation)[0],
            "operations": [op.model_dump() for op in r.operations],
        }
        for r in context.prior_repairs
    ]

    prepared = PreparedContext(
        notebook_id=context.notebook_id,
        version_id=context.version_id,
        cells=cells,
        omitted_cell_ids=omitted_ids,
        static_findings=findings,
        available_files=files,
        environment=env,
        execution=exec_summary,
        prior_repairs=repairs,
        warnings=warnings,
        blocked_for_sensitive_data=False,
    )

    canonical_payload = json.dumps(
        prepared.model_dump(exclude={"context_sha256"}),
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
    return prepared.model_copy(update={"context_sha256": digest})

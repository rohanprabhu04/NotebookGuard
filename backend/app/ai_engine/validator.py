"""Strict JSON schema, cell ID, operation, and hash validation for AI outputs (Owner: Member 3)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Annotated, Literal, Union

from pydantic import Field, ValidationError

from app.schemas.dtos import (
    AIContext,
    AIProposal,
    IssueCategory,
    MoveCellOperation,
    Operation,
    ReplaceCellOperation,
    Severity,
    StrictModel,
)

MAX_REPLACEMENT_SOURCE_CHARS = 20_000

_PIP_INSTALL_PATTERN = re.compile(
    r"(?im)^[ \t]*(?:!pip|%pip|pip\s+install|pip3\s+install)\b|subprocess\.(?:run|check_call|Popen).*pip"
)


class _ModelReplaceCellOp(StrictModel):
    op: Literal["replace_cell"]
    cell_id: str
    replacement_source: str
    expected_source_sha256: str | None = None  # Ignored; recomputed from real source


class _ModelMoveCellOp(StrictModel):
    op: Literal["move_cell"]
    cell_id: str
    before_cell_id: str
    expected_source_sha256: str | None = None  # Ignored; recomputed from real source


_ModelOperation = Annotated[
    Union[_ModelReplaceCellOp, _ModelMoveCellOp],
    Field(discriminator="op"),
]


class _ModelProposal(StrictModel):
    existing_issue_id: str | None = None
    category: IssueCategory
    cell_id: str | None = None
    severity: Severity
    message: str = Field(min_length=1, max_length=500)
    evidence: list[str] = Field(default_factory=list)
    explanation: str = Field(min_length=1, max_length=4000)
    assumptions: list[str] = Field(default_factory=list)
    operations: list[_ModelOperation] = Field(default_factory=list)


class _ModelResponse(StrictModel):
    summary: str | None
    proposals: list[_ModelProposal]


@dataclass(frozen=True)
class ValidationOutcome:
    valid_structure: bool
    summary: str | None
    proposals: list[AIProposal]
    warnings: list[str]
    error_reason: str | None = None


def compute_source_sha256(source: str) -> str:
    """Compute UTF-8 SHA-256 hash matching backend repair engine semantics."""
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _strip_markdown_fences(raw_text: str) -> str:
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return stripped


def _validate_operations(
    raw_proposal: _ModelProposal,
    cell_sources: dict[str, str],
    touched_cells: set[str],
    warnings: list[str],
) -> tuple[list[Operation], bool]:
    """Validate and materialize Operations with backend-computed SHA-256 hashes.

    Returns (validated_operations, proposal_valid).
    """
    if raw_proposal.category == "missing_resource" and raw_proposal.operations:
        warnings.append(
            "Stripped operations from missing_resource proposal because absent resources require human upload."
        )
        return [], True

    validated_ops: list[Operation] = []
    proposal_cells: set[str] = set()

    for op in raw_proposal.operations:
        if op.cell_id not in cell_sources:
            warnings.append(
                f"Rejected proposal '{raw_proposal.message}': hallucinated cell_id '{op.cell_id}'."
            )
            return [], False

        if op.cell_id in touched_cells or op.cell_id in proposal_cells:
            warnings.append(
                f"Dropped conflicting duplicate operation targeting cell '{op.cell_id}'."
            )
            continue

        source_hash = compute_source_sha256(cell_sources[op.cell_id])

        if isinstance(op, _ModelReplaceCellOp):
            if not op.replacement_source.strip():
                warnings.append(
                    f"Rejected proposal '{raw_proposal.message}': empty replacement_source."
                )
                return [], False
            if len(op.replacement_source) > MAX_REPLACEMENT_SOURCE_CHARS:
                warnings.append(
                    f"Rejected proposal '{raw_proposal.message}': replacement_source exceeds size limit."
                )
                return [], False
            if raw_proposal.category == "missing_dependency" and _PIP_INSTALL_PATTERN.search(
                op.replacement_source
            ):
                warnings.append(
                    f"Stripped arbitrary pip install command from missing_dependency proposal for cell '{op.cell_id}'."
                )
                continue

            validated_ops.append(
                ReplaceCellOperation(
                    op="replace_cell",
                    cell_id=op.cell_id,
                    expected_source_sha256=source_hash,
                    replacement_source=op.replacement_source,
                )
            )
            proposal_cells.add(op.cell_id)

        elif isinstance(op, _ModelMoveCellOp):
            if op.before_cell_id not in cell_sources:
                warnings.append(
                    f"Rejected proposal '{raw_proposal.message}': hallucinated before_cell_id '{op.before_cell_id}'."
                )
                return [], False
            if op.cell_id == op.before_cell_id:
                warnings.append(
                    f"Rejected proposal '{raw_proposal.message}': move_cell targets itself ('{op.cell_id}')."
                )
                return [], False

            validated_ops.append(
                MoveCellOperation(
                    op="move_cell",
                    cell_id=op.cell_id,
                    before_cell_id=op.before_cell_id,
                    expected_source_sha256=source_hash,
                )
            )
            proposal_cells.add(op.cell_id)

    touched_cells.update(proposal_cells)
    return validated_ops, True


def validate_model_response(raw_text: str, context: AIContext) -> ValidationOutcome:
    """Strictly parse and validate Agnes response against AIContext."""
    cleaned = _strip_markdown_fences(raw_text)
    try:
        parsed_json = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return ValidationOutcome(
            valid_structure=False,
            summary=None,
            proposals=[],
            warnings=[f"AI returned malformed JSON: {exc.msg}."],
            error_reason=f"Invalid JSON: {exc.msg}",
        )

    if not isinstance(parsed_json, dict):
        return ValidationOutcome(
            valid_structure=False,
            summary=None,
            proposals=[],
            warnings=["AI response root must be a JSON object."],
            error_reason="Root JSON value is not an object",
        )

    try:
        model_resp = _ModelResponse.model_validate(parsed_json)
    except ValidationError as exc:
        first_err = exc.errors()[0]["msg"] if exc.errors() else "schema mismatch"
        return ValidationOutcome(
            valid_structure=False,
            summary=None,
            proposals=[],
            warnings=[f"AI response failed schema validation: {first_err}."],
            error_reason=f"Schema validation error: {first_err}",
        )

    cell_sources = {c.cell_id: c.source for c in context.cells}
    valid_issue_ids = {i.issue_id for i in context.static_findings}
    warnings: list[str] = []
    validated_proposals: list[AIProposal] = []
    touched_cells: set[str] = set()

    for raw_prop in model_resp.proposals:
        if raw_prop.existing_issue_id is not None and raw_prop.existing_issue_id not in valid_issue_ids:
            warnings.append(
                f"Rejected proposal '{raw_prop.message}': unknown existing_issue_id '{raw_prop.existing_issue_id}'."
            )
            continue

        if raw_prop.cell_id is not None and raw_prop.cell_id not in cell_sources:
            warnings.append(
                f"Rejected proposal '{raw_prop.message}': hallucinated cell_id '{raw_prop.cell_id}'."
            )
            continue

        validated_ops, prop_ok = _validate_operations(
            raw_prop,
            cell_sources,
            touched_cells,
            warnings,
        )
        if not prop_ok:
            continue

        validated_proposals.append(
            AIProposal(
                existing_issue_id=raw_prop.existing_issue_id,
                category=raw_prop.category,
                cell_id=raw_prop.cell_id,
                severity=raw_prop.severity,
                message=raw_prop.message,
                evidence=raw_prop.evidence,
                explanation=raw_prop.explanation,
                assumptions=raw_prop.assumptions,
                operations=validated_ops,
            )
        )

    # If the model proposed items but every single one was invalid/hallucinated, treat as invalid_response
    if model_resp.proposals and not validated_proposals:
        return ValidationOutcome(
            valid_structure=False,
            summary=None,
            proposals=[],
            warnings=warnings or ["All AI proposals failed validation."],
            error_reason="All proposals failed semantic validation",
        )

    return ValidationOutcome(
        valid_structure=True,
        summary=model_resp.summary,
        proposals=validated_proposals,
        warnings=warnings,
    )

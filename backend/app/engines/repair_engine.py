"""Deterministic repair application engine (Owner: Member 2)."""

from __future__ import annotations

import ast
import copy
from dataclasses import dataclass
from typing import Any

import nbformat

from app.engines.static_analyzer import preprocess_cell_for_ast
from app.schemas.dtos import (
    Cell,
    MoveCellOperation,
    Repair,
    ReplaceCellOperation,
    Version,
)
from app.services.storage_service import (
    compute_sha256,
    compute_source_sha256,
    normalize_source,
)


class RepairValidationError(Exception):
    """Raised when repair operations fail hash, conflict, or syntax checks."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class AppliedRepairResult:
    cells: list[Cell]
    notebook_bytes: bytes
    notebook_sha256: str
    warnings: list[str]


def _validate_python_syntax(cell: Cell) -> str | None:
    """Validate ordinary Python syntax for code cells; return warning if magic-containing."""
    if cell.cell_type != "code":
        return None
    pcell = preprocess_cell_for_ast(cell)
    if pcell.non_python_magic:
        return f"Cell '{cell.cell_id}' uses non-Python magic '%%{pcell.non_python_magic}'; Python syntax check skipped."
    try:
        ast.parse(pcell.clean_source)
    except SyntaxError as exc:
        raise RepairValidationError(
            "INVALID_REQUEST",
            f"Replacement source in cell '{cell.cell_id}' has invalid Python syntax at line {exc.lineno}: {exc.msg}",
        ) from exc
    if pcell.magic_lines:
        return f"Cell '{cell.cell_id}' contains IPython magic/shell lines; only Python lines were syntax-checked."
    return None


def _rebuild_ipynb_bytes(original_raw_bytes: bytes | None, cells: list[Cell]) -> bytes:
    """Serialize updated cells into a clean nbformat v4 .ipynb with cleared code outputs/counts."""
    base_meta: dict[str, Any] = {
        "kernelspec": {
            "display_name": "Python 3",
            "language": "python",
            "name": "python3",
        },
        "language_info": {"name": "python"},
    }
    nbformat_minor = 5
    if original_raw_bytes:
        try:
            loaded = nbformat.reads(original_raw_bytes.decode("utf-8"), as_version=4)
            if isinstance(loaded.get("metadata"), dict):
                base_meta = copy.deepcopy(dict(loaded["metadata"]))
            if isinstance(loaded.get("nbformat_minor"), int):
                nbformat_minor = max(5, loaded["nbformat_minor"])
        except Exception:
            pass

    nb = nbformat.v4.new_notebook(metadata=base_meta)
    nb["nbformat"] = 4
    nb["nbformat_minor"] = nbformat_minor

    nb_cells = []
    for cell in cells:
        if cell.cell_type == "code":
            c = nbformat.v4.new_code_cell(source=cell.source)
            c["id"] = cell.cell_id
            c["execution_count"] = None
            c["outputs"] = []
        elif cell.cell_type == "markdown":
            c = nbformat.v4.new_markdown_cell(source=cell.source)
            c["id"] = cell.cell_id
        else:
            c = nbformat.v4.new_raw_cell(source=cell.source)
            c["id"] = cell.cell_id
        nb_cells.append(c)

    nb["cells"] = nb_cells
    serialized = nbformat.writes(nb)
    return serialized.encode("utf-8")


def apply_operations_to_cells(
    version: Version,
    cells: list[Cell],
    approved_repairs: list[Repair],
    *,
    original_raw_bytes: bytes | None = None,
) -> AppliedRepairResult:
    """Validate source SHA-256 hashes, detect conflicts, and build updated cells + .ipynb bytes."""
    if not approved_repairs:
        raise RepairValidationError("INVALID_REQUEST", "At least one repair is required.")

    for rep in approved_repairs:
        if rep.version_id != version.version_id:
            raise RepairValidationError(
                "REPAIR_CONFLICT",
                f"Repair '{rep.repair_id}' targets version '{rep.version_id}', not '{version.version_id}'.",
            )
        if rep.applied_version_id is not None:
            raise RepairValidationError(
                "REPAIR_CONFLICT",
                f"Repair '{rep.repair_id}' has already been applied.",
            )
        if rep.decision not in ("accepted", "edited"):
            raise RepairValidationError(
                "REPAIR_CONFLICT",
                f"Repair '{rep.repair_id}' must be accepted or edited before applying.",
            )
        if not rep.operations:
            raise RepairValidationError(
                "REPAIR_CONFLICT",
                f"Repair '{rep.repair_id}' contains no executable operations.",
            )

    cell_map: dict[str, Cell] = {c.cell_id: c for c in cells}
    replaced_cells: set[str] = set()
    moved_cells: set[str] = set()
    move_targets: set[str] = set()
    replace_ops: list[ReplaceCellOperation] = []
    move_ops: list[MoveCellOperation] = []

    # First pass: validate all targets, expected SHA-256 hashes, and conflicts before mutating
    for rep in approved_repairs:
        for op in rep.operations:
            target = cell_map.get(op.cell_id)
            if target is None:
                raise RepairValidationError(
                    "REPAIR_CONFLICT",
                    f"Operation references missing cell_id '{op.cell_id}'.",
                )
            actual_sha = compute_source_sha256(target.source)
            if op.expected_source_sha256 != actual_sha:
                raise RepairValidationError(
                    "STALE_VERSION",
                    f"Source hash mismatch for cell '{op.cell_id}' (expected {op.expected_source_sha256}, actual {actual_sha}).",
                )

            if isinstance(op, ReplaceCellOperation):
                if op.cell_id in replaced_cells:
                    raise RepairValidationError(
                        "REPAIR_CONFLICT",
                        f"Conflicting replace_cell operations target cell '{op.cell_id}'.",
                    )
                replaced_cells.add(op.cell_id)
                replace_ops.append(op)
            elif isinstance(op, MoveCellOperation):
                if op.cell_id == op.before_cell_id:
                    raise RepairValidationError(
                        "REPAIR_CONFLICT",
                        f"Ambiguous move_cell: cell '{op.cell_id}' cannot be moved before itself.",
                    )
                if op.before_cell_id not in cell_map:
                    raise RepairValidationError(
                        "REPAIR_CONFLICT",
                        f"move_cell references missing before_cell_id '{op.before_cell_id}'.",
                    )
                if op.cell_id in moved_cells:
                    raise RepairValidationError(
                        "REPAIR_CONFLICT",
                        f"Conflicting move_cell operations target cell '{op.cell_id}'.",
                    )
                moved_cells.add(op.cell_id)
                move_targets.add(op.before_cell_id)
                move_ops.append(op)

    # Reject ambiguous chained moves where a moved cell is also another move's anchor
    if moved_cells & move_targets:
        overlap = sorted(moved_cells & move_targets)
        raise RepairValidationError(
            "REPAIR_CONFLICT",
            f"Ambiguous overlapping move operations involving cell(s): {', '.join(overlap)}.",
        )

    # Second pass: apply replacements and clear stale outputs/counts
    updated_map: dict[str, Cell] = {}
    warnings: list[str] = []
    for c in cells:
        updated_map[c.cell_id] = Cell(
            cell_id=c.cell_id,
            cell_index=c.cell_index,
            cell_type=c.cell_type,
            source=normalize_source(c.source),
            execution_count=None,
            saved_outputs=[],
        )

    for op in replace_ops:
        existing = updated_map[op.cell_id]
        new_cell = Cell(
            cell_id=existing.cell_id,
            cell_index=existing.cell_index,
            cell_type=existing.cell_type,
            source=normalize_source(op.replacement_source),
            execution_count=None,
            saved_outputs=[],
        )
        warn = _validate_python_syntax(new_cell)
        if warn:
            warnings.append(warn)
        updated_map[op.cell_id] = new_cell

    ordered_ids = [c.cell_id for c in cells]

    # Third pass: apply deterministic moves
    for mop in move_ops:
        ordered_ids.remove(mop.cell_id)
        insert_idx = ordered_ids.index(mop.before_cell_id)
        ordered_ids.insert(insert_idx, mop.cell_id)

    final_cells = [
        Cell(
            cell_id=updated_map[cid].cell_id,
            cell_index=idx,
            cell_type=updated_map[cid].cell_type,
            source=updated_map[cid].source,
            execution_count=None,
            saved_outputs=[],
        )
        for idx, cid in enumerate(ordered_ids)
    ]

    nb_bytes = _rebuild_ipynb_bytes(original_raw_bytes, final_cells)
    nb_sha = compute_sha256(nb_bytes)
    return AppliedRepairResult(
        cells=final_cells,
        notebook_bytes=nb_bytes,
        notebook_sha256=nb_sha,
        warnings=warnings,
    )


def apply_repairs(
    version: Version,
    approved_repairs: list[Repair],
    *,
    cells: list[Cell] | None = None,
    new_version_id: str = "",
    created_at: str = "",
) -> Version:
    """Validate source SHA-256 hashes and produce a new Version DTO (canonical engine interface)."""
    if cells is None:
        raise RepairValidationError(
            "INVALID_REQUEST",
            "Cell list is required to apply repairs deterministically.",
        )
    res = apply_operations_to_cells(version, cells, approved_repairs)
    return Version(
        version_id=new_version_id or version.version_id,
        notebook_id=version.notebook_id,
        parent_version_id=version.version_id,
        sha256=res.notebook_sha256,
        created_at=created_at or version.created_at,
    )

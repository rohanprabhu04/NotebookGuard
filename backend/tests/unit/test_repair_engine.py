"""Unit tests for deterministic repair engine."""

from __future__ import annotations

import pytest

from app.engines.parser import parse_notebook_bytes
from app.engines.repair_engine import RepairValidationError, apply_operations_to_cells
from app.schemas.dtos import (
    Cell,
    MoveCellOperation,
    Repair,
    ReplaceCellOperation,
    Version,
)
from app.services.storage_service import compute_source_sha256
from tests.conftest import make_ipynb_bytes


def _make_version(cells: list[Cell]) -> Version:
    return Version(
        version_id="v1",
        notebook_id="n1",
        parent_version_id=None,
        sha256="origsha",
        created_at="2026-12-13T00:00:00Z",
    )


def test_apply_replace_and_move_clears_outputs_and_preserves_cell_ids():
    raw = make_ipynb_bytes(
        [
            ("code", "y = x + 1", {"id": "c1", "execution_count": 2, "outputs": [{"output_type": "stream", "name": "stdout", "text": "hi"}]}),
            ("code", "x = 10", {"id": "c2", "execution_count": 1, "outputs": []}),
        ]
    )
    cells = parse_notebook_bytes(raw).cells
    ver = _make_version(cells)

    rep_move = Repair(
        repair_id="r1",
        issue_id="i1",
        version_id="v1",
        operations=[
            MoveCellOperation(
                op="move_cell",
                cell_id="c2",
                before_cell_id="c1",
                expected_source_sha256=compute_source_sha256(cells[1].source),
            )
        ],
        explanation="Move x=10 before y=x+1",
        assumptions=[],
        decision="accepted",
        applied_version_id=None,
    )
    rep_edit = Repair(
        repair_id="r2",
        issue_id="i2",
        version_id="v1",
        operations=[
            ReplaceCellOperation(
                op="replace_cell",
                cell_id="c1",
                expected_source_sha256=compute_source_sha256(cells[0].source),
                replacement_source="y = x + 2",
            )
        ],
        explanation="Update formula",
        assumptions=[],
        decision="edited",
        applied_version_id=None,
    )

    res = apply_operations_to_cells(ver, cells, [rep_move, rep_edit], original_raw_bytes=raw)
    assert [c.cell_id for c in res.cells] == ["c2", "c1"]
    assert res.cells[0].cell_index == 0
    assert res.cells[1].cell_index == 1
    assert res.cells[1].source == "y = x + 2"
    assert all(c.execution_count is None and c.saved_outputs == [] for c in res.cells)

    reparsed = parse_notebook_bytes(res.notebook_bytes).cells
    assert [c.cell_id for c in reparsed] == ["c2", "c1"]


def test_rejects_stale_hash_conflicts_and_bad_syntax():
    cells = [
        Cell(cell_id="c1", cell_index=0, cell_type="code", source="a = 1", execution_count=None, saved_outputs=[]),
        Cell(cell_id="c2", cell_index=1, cell_type="code", source="b = 2", execution_count=None, saved_outputs=[]),
    ]
    ver = _make_version(cells)

    stale_rep = Repair(
        repair_id="r1",
        issue_id="i1",
        version_id="v1",
        operations=[
            ReplaceCellOperation(
                op="replace_cell",
                cell_id="c1",
                expected_source_sha256="wrong_hash",
                replacement_source="a = 2",
            )
        ],
        explanation="stale",
        assumptions=[],
        decision="accepted",
        applied_version_id=None,
    )
    with pytest.raises(RepairValidationError) as exc:
        apply_operations_to_cells(ver, cells, [stale_rep])
    assert exc.value.code == "STALE_VERSION"

    sha1 = compute_source_sha256("a = 1")
    conflict_a = Repair(
        repair_id="r1",
        issue_id="i1",
        version_id="v1",
        operations=[ReplaceCellOperation(op="replace_cell", cell_id="c1", expected_source_sha256=sha1, replacement_source="a = 2")],
        explanation="a",
        assumptions=[],
        decision="accepted",
        applied_version_id=None,
    )
    conflict_b = Repair(
        repair_id="r2",
        issue_id="i2",
        version_id="v1",
        operations=[ReplaceCellOperation(op="replace_cell", cell_id="c1", expected_source_sha256=sha1, replacement_source="a = 3")],
        explanation="b",
        assumptions=[],
        decision="accepted",
        applied_version_id=None,
    )
    with pytest.raises(RepairValidationError) as exc2:
        apply_operations_to_cells(ver, cells, [conflict_a, conflict_b])
    assert exc2.value.code == "REPAIR_CONFLICT"

    bad_syntax = Repair(
        repair_id="r3",
        issue_id="i1",
        version_id="v1",
        operations=[ReplaceCellOperation(op="replace_cell", cell_id="c1", expected_source_sha256=sha1, replacement_source="def broken(:\n")],
        explanation="bad",
        assumptions=[],
        decision="accepted",
        applied_version_id=None,
    )
    with pytest.raises(RepairValidationError) as exc3:
        apply_operations_to_cells(ver, cells, [bad_syntax])
    assert exc3.value.code == "INVALID_REQUEST"

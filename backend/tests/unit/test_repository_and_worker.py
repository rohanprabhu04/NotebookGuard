"""Unit tests for SQLite/SQLAlchemy repository constraints, worker claim, and restart recovery."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app.database.repository import ConflictError, NotFoundError
from app.schemas.dtos import (
    Cell,
    Issue,
    Repair,
    ReplaceCellOperation,
)
from app.services.storage_service import compute_source_sha256


def _seed_notebook(repo):
    c1 = Cell(
        cell_id="c1",
        cell_index=0,
        cell_type="code",
        source="x = open('/abs/data.csv').read()",
        execution_count=1,
        saved_outputs=[],
    )
    nb = repo.create_notebook(
        metadata={
            "notebook_id": "n1",
            "filename": "exp.ipynb",
            "total_cells": 1,
            "code_cells": 1,
            "markdown_cells": 0,
        },
        original_version={
            "version_id": "v1",
            "storage_key": "n1/versions/v1.ipynb",
            "sha256": "sha_v1",
            "cells": [c1],
        },
        files=[
            {
                "file_id": "f1",
                "relative_path": "data/data.csv",
                "storage_key": "n1/resources/f1",
                "size_bytes": 10,
                "sha256": "sha_f1",
            }
        ],
    )
    return nb, c1


def test_foreign_keys_and_check_constraints_enforced(db, repo):
    _seed_notebook(repo)
    with pytest.raises(IntegrityError):
        repo.create_analysis("v1", None, None, "bogus_status", [])  # type: ignore[arg-type]

    with pytest.raises(NotFoundError):
        repo.get_version("v1", notebook_id="other_nb")


def test_repair_review_preserves_original_and_prevents_stale_or_post_apply_edits(repo):
    nb, c1 = _seed_notebook(repo)
    repo.create_analysis("v1", None, None, "completed", [], analysis_id="a1")
    sha1 = compute_source_sha256(c1.source)
    iss = Issue(
        issue_id="i1",
        analysis_id="a1",
        version_id="v1",
        category="hardcoded_path",
        cell_id="c1",
        cell_index=0,
        severity="high",
        status="potential",
        source="static",
        message="Hardcoded path",
        evidence=[],
        explanation=None,
        repair_ids=[],
    )
    op = ReplaceCellOperation(
        op="replace_cell",
        cell_id="c1",
        expected_source_sha256=sha1,
        replacement_source="x = open('data/data.csv').read()",
    )
    rep = Repair(
        repair_id="r1",
        issue_id="i1",
        version_id="v1",
        operations=[op],
        explanation="Use relative path",
        assumptions=[],
        decision="pending",
        applied_version_id=None,
    )
    repo.save_findings("a1", [iss], [rep])

    edited_op = ReplaceCellOperation(
        op="replace_cell",
        cell_id="c1",
        expected_source_sha256=sha1,
        replacement_source="x = open('data/data.csv', encoding='utf-8').read()",
    )
    reviewed = repo.review_repair("r1", "edited", [edited_op])
    assert reviewed.decision == "edited"
    assert reviewed.operations[0].replacement_source == edited_op.replacement_source

    new_ver = repo.commit_repaired_version(
        parent_id="v1",
        version={
            "version_id": "v2",
            "storage_key": "n1/versions/v2.ipynb",
            "sha256": "sha_v2",
            "cells": [c1.model_copy(update={"source": edited_op.replacement_source, "execution_count": None})],
        },
        repair_ids=["r1"],
        notebook_id="n1",
    )
    assert new_ver.version_id == "v2"
    assert repo.get_notebook("n1").current_version_id == "v2"

    # Cannot edit already-applied repair
    with pytest.raises(ConflictError) as exc:
        repo.review_repair("r1", "rejected")
    assert exc.value.code == "REPAIR_CONFLICT"


def test_worker_claim_atomicity_and_stale_job_recovery(db, repo):
    _seed_notebook(repo)
    job = repo.create_job("n1", "v1", "analyze", {"version_id": "v1", "run_baseline": False, "allow_ai": False})

    # Active job conflict blocks duplicate job on same notebook
    with pytest.raises(ConflictError) as exc:
        repo.create_job("n1", "v1", "execute", {"version_id": "v1"})
    assert exc.value.code == "JOB_ACTIVE"

    claimed1 = repo.claim_next_job()
    assert claimed1 is not None
    assert claimed1[0].job_id == job.job_id
    assert claimed1[0].status == "running"

    # Second claim sees running job and returns None
    assert repo.claim_next_job() is None

    # Simulate worker crash -> restart recovery marks running job failed
    recovered = repo.recover_stale_jobs()
    assert recovered == 1
    failed_job = repo.get_job(job.job_id)
    assert failed_job.status == "failed"
    assert failed_job.error is not None
    assert failed_job.error.code == "WORKER_RESTARTED"

"""Unit tests for Phase 4: untrusted result collector, sanitization, and reconciliation."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from unittest.mock import patch

import nbformat
import pytest
from app.execution.container_manager import ContainerRunOutcome
from app.execution.result_collector import (
    ExpectedCodeCell,
    _sanitize_nb_outputs,
    cleanup_stale_artifact_staging,
    collect_execution_outputs,
)
from app.schemas.dtos import Environment


def _sample_env() -> Environment:
    return Environment(
        image_id="sha256:sandbox-img",
        python_version="3.11.12",
        platform="Linux-6.6.0-x86_64",
        packages={"numpy": "2.4.6", "pandas": "3.1.2"},
        network_enabled=False,
        resource_hashes={"data/data.csv": "abc123"},
    )


def _sample_outcome(**overrides) -> ContainerRunOutcome:
    defaults = {
        "execution_id": "exec-1",
        "image_id": "sha256:sandbox-img",
        "exit_code": 0,
        "timed_out": False,
        "oom_killed": False,
        "duration_ms": 250,
        "stdout_tail": "ok\n",
        "stderr_tail": "",
    }
    defaults.update(overrides)
    return ContainerRunOutcome(**defaults)


def _write_nb(path: Path, cells: list[nbformat.NotebookNode], minor: int = 5) -> None:
    nb = nbformat.v4.new_notebook(cells=cells)
    nb["nbformat_minor"] = minor
    path.write_text(nbformat.writes(nb), encoding="utf-8")


def test_collect_valid_passed_run_sanitizes_outputs_and_stages_artifacts(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    staging_root = tmp_path / "staging"

    png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
    c1 = nbformat.v4.new_code_cell(
        "print('hello')",
        id="c1",
        outputs=[
            nbformat.v4.new_output(
                output_type="display_data",
                data={
                    "text/plain": "safe_text",
                    "text/html": "<script>alert(1)</script>",
                    "image/svg+xml": "<svg onload=alert(1)/>",
                    "application/javascript": "alert(1)",
                    "image/png": png_b64,
                },
            )
        ],
    )
    c2 = nbformat.v4.new_code_cell(
        "x = 2",
        id="c2",
        outputs=[
            nbformat.v4.new_output(
                output_type="execute_result",
                execution_count=2,
                data={"text/plain": "2"},
            )
        ],
    )
    _write_nb(out_dir / "executed.ipynb", [c1, c2])
    # Direct unit check: boolean execution_count is rejected by _sanitize_nb_outputs
    sanitized_bool = _sanitize_nb_outputs(
        [{"output_type": "execute_result", "execution_count": True, "data": {"text/plain": "2"}}]
    )
    assert len(sanitized_bool) == 1
    assert sanitized_bool[0].get("execution_count") is None

    result_payload = {
        "schema_version": "1.0",
        "status": "passed",
        "duration_ms": 180,
        "total_code_cells": 2,
        "completed_code_cells": 2,
        "failed_cell_index": None,
        "failed_cell_id": None,
        "error": None,
        "cells": [
            {
                "cell_index": 0,
                "cell_id": "c1",
                "status": "passed",
                "duration_ms": 100,
                "error": None,
                "output_excerpt": "\x1b[32mhello\x1b[0m\x00",
            },
            {
                "cell_index": 1,
                "cell_id": "c2",
                "status": "passed",
                "duration_ms": 80,
                "error": None,
                "output_excerpt": None,
            },
        ],
    }
    (out_dir / "result.json").write_text(json.dumps(result_payload), encoding="utf-8")

    expected = [
        ExpectedCodeCell(cell_index=0, cell_id="c1", has_explicit_id=True),
        ExpectedCodeCell(cell_index=1, cell_id="c2", has_explicit_id=True),
    ]
    res = collect_execution_outputs(
        outcome=_sample_outcome(),
        out_dir=out_dir,
        version_id="v1",
        expected_cells=expected,
        environment=_sample_env(),
        run_timeout_seconds=180,
        staging_root=staging_root,
    )

    ex = res.execution
    assert ex.status == "passed"
    assert ex.total_code_cells == 2
    assert ex.completed_code_cells == 2
    assert ex.duration_ms == 180
    assert ex.failed_cell_id is None
    assert ex.cells[0].output_excerpt == "hello"
    assert ex.environment is not None
    assert ex.environment.resource_hashes == {"data/data.csv": "abc123"}

    assert res.executed_notebook_artifact_path is not None
    staged_nb = nbformat.reads(
        Path(res.executed_notebook_artifact_path).read_text(encoding="utf-8"),
        as_version=4,
    )
    out_data = staged_nb.cells[0]["outputs"][0]["data"]
    assert "text/plain" in out_data
    assert "image/png" in out_data
    assert "text/html" not in out_data
    assert "image/svg+xml" not in out_data
    assert "application/javascript" not in out_data

    assert res.logs_artifact_path is not None
    logs_data = json.loads(Path(res.logs_artifact_path).read_text(encoding="utf-8"))
    assert logs_data["execution_id"] == "exec-1"
    assert logs_data["status"] == "passed"
    assert len(logs_data["cells"]) == 2


def test_collect_rejects_symlinks_and_oversize_artifacts(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    staging_root = tmp_path / "staging"
    expected = [ExpectedCodeCell(cell_index=0, cell_id="c1", has_explicit_id=True)]

    (out_dir / "result.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "status": "passed",
                "duration_ms": 10,
                "total_code_cells": 1,
                "completed_code_cells": 1,
                "failed_cell_index": None,
                "failed_cell_id": None,
                "error": None,
                "cells": [
                    {
                        "cell_index": 0,
                        "cell_id": "c1",
                        "status": "passed",
                        "duration_ms": 10,
                        "error": None,
                        "output_excerpt": None,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    _write_nb(out_dir / "executed.ipynb", [nbformat.v4.new_code_cell("print(1)", id="c1")])

    # 1. Symlink result.json or executed.ipynb rejected
    orig_is_symlink = Path.is_symlink

    def _fake_symlink(self: Path) -> bool:
        if self.name == "result.json":
            return True
        return orig_is_symlink(self)

    with patch.object(Path, "is_symlink", _fake_symlink):
        res_sym = collect_execution_outputs(
            outcome=_sample_outcome(execution_id="exec-sym"),
            out_dir=out_dir,
            version_id="v1",
            expected_cells=expected,
            environment=_sample_env(),
            run_timeout_seconds=180,
            staging_root=staging_root,
        )
    assert res_sym.execution.status == "error"
    assert "symlink" in (res_sym.execution.error or "").lower()

    # 2. Oversize executed.ipynb (> 20 MB) rejected without reading into memory
    with patch("app.execution.result_collector.MAX_EXECUTED_NOTEBOOK_BYTES", 10):
        res_big = collect_execution_outputs(
            outcome=_sample_outcome(execution_id="exec-big"),
            out_dir=out_dir,
            version_id="v1",
            expected_cells=expected,
            environment=_sample_env(),
            run_timeout_seconds=180,
            staging_root=staging_root,
        )
    assert res_big.execution.status == "error"
    assert "exceeds limit" in (res_big.execution.error or "")
    assert res_big.executed_notebook_artifact_path is None


def test_collect_rejects_malformed_and_tampered_runner_claims(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    staging_root = tmp_path / "staging"
    expected = [
        ExpectedCodeCell(cell_index=0, cell_id="c1", has_explicit_id=True),
        ExpectedCodeCell(cell_index=1, cell_id="c2", has_explicit_id=True),
    ]

    # Case 1: Malformed JSON
    (out_dir / "result.json").write_text("{bad json", encoding="utf-8")
    res_bad = collect_execution_outputs(
        outcome=_sample_outcome(execution_id="exec-badjson"),
        out_dir=out_dir,
        version_id="v1",
        expected_cells=expected,
        environment=_sample_env(),
        run_timeout_seconds=180,
        staging_root=staging_root,
    )
    assert res_bad.execution.status == "error"
    assert res_bad.execution.completed_code_cells == 0
    assert [c.status for c in res_bad.execution.cells] == ["not_run", "not_run"]

    # Case 2: Extra unexpected field (extra="forbid")
    (out_dir / "result.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "status": "passed",
                "duration_ms": 10,
                "total_code_cells": 2,
                "completed_code_cells": 2,
                "failed_cell_index": None,
                "failed_cell_id": None,
                "error": None,
                "cells": [],
                "extra_hack": True,
            }
        ),
        encoding="utf-8",
    )
    res_extra = collect_execution_outputs(
        outcome=_sample_outcome(execution_id="exec-extra"),
        out_dir=out_dir,
        version_id="v1",
        expected_cells=expected,
        environment=_sample_env(),
        run_timeout_seconds=180,
        staging_root=staging_root,
    )
    assert res_extra.execution.status == "error"

    # Case 3: Cell count mismatch / spoofed passed claim when cell 2 failed
    (out_dir / "result.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "status": "passed",
                "duration_ms": 20,
                "total_code_cells": 2,
                "completed_code_cells": 2,
                "failed_cell_index": None,
                "failed_cell_id": None,
                "error": None,
                "cells": [
                    {
                        "cell_index": 0,
                        "cell_id": "c1",
                        "status": "passed",
                        "duration_ms": 10,
                        "error": None,
                        "output_excerpt": None,
                    },
                    {
                        "cell_index": 1,
                        "cell_id": "c2",
                        "status": "failed",
                        "duration_ms": 10,
                        "error": "NameError",
                        "output_excerpt": None,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    res_spoof = collect_execution_outputs(
        outcome=_sample_outcome(execution_id="exec-spoof"),
        out_dir=out_dir,
        version_id="v1",
        expected_cells=expected,
        environment=_sample_env(),
        run_timeout_seconds=180,
        staging_root=staging_root,
    )
    assert res_spoof.execution.status == "error"
    assert res_spoof.execution.completed_code_cells == 0

    # Case 4: Valid result.json but corrupted executed.ipynb -> fails closed as error and drops notebook artifact
    (out_dir / "result.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "status": "passed",
                "duration_ms": 20,
                "total_code_cells": 2,
                "completed_code_cells": 2,
                "failed_cell_index": None,
                "failed_cell_id": None,
                "error": None,
                "cells": [
                    {"cell_index": 0, "cell_id": "c1", "status": "passed", "duration_ms": 10, "error": None, "output_excerpt": None},
                    {"cell_index": 1, "cell_id": "c2", "status": "passed", "duration_ms": 10, "error": None, "output_excerpt": None},
                ],
            }
        ),
        encoding="utf-8",
    )
    (out_dir / "executed.ipynb").write_text("{corrupt notebook", encoding="utf-8")
    res_badnb = collect_execution_outputs(
        outcome=_sample_outcome(execution_id="exec-badnb"),
        out_dir=out_dir,
        version_id="v1",
        expected_cells=expected,
        environment=_sample_env(),
        run_timeout_seconds=180,
        staging_root=staging_root,
    )
    assert res_badnb.execution.status == "error"
    assert res_badnb.executed_notebook_artifact_path is None
    assert "executed.ipynb" in (res_badnb.execution.error or "")

    # Case 5: Unsafe execution_id rejected before writing staging files
    with pytest.raises(ValueError, match="execution_id"):
        collect_execution_outputs(
            outcome=_sample_outcome(execution_id="../escape"),
            out_dir=out_dir,
            version_id="v1",
            expected_cells=expected,
            environment=_sample_env(),
            run_timeout_seconds=180,
            staging_root=staging_root,
        )


def test_collect_reconciles_host_timeout_oom_and_nonzero_exit(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    staging_root = tmp_path / "staging"
    expected = [ExpectedCodeCell(cell_index=0, cell_id="c1", has_explicit_id=True)]

    # Forged passed result.json inside container, but host observed timeout / OOM / exit 2
    (out_dir / "result.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "status": "passed",
                "duration_ms": 10,
                "total_code_cells": 1,
                "completed_code_cells": 1,
                "failed_cell_index": None,
                "failed_cell_id": None,
                "error": None,
                "cells": [
                    {
                        "cell_index": 0,
                        "cell_id": "c1",
                        "status": "passed",
                        "duration_ms": 10,
                        "error": None,
                        "output_excerpt": None,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    res_to = collect_execution_outputs(
        outcome=_sample_outcome(execution_id="exec-to", timed_out=True, exit_code=137),
        out_dir=out_dir,
        version_id="v1",
        expected_cells=expected,
        environment=_sample_env(),
        run_timeout_seconds=5,
        staging_root=staging_root,
    )
    assert res_to.execution.status == "timeout"
    assert res_to.execution.completed_code_cells == 0
    assert [c.status for c in res_to.execution.cells] == ["not_run"]
    assert "wall-clock timeout" in (res_to.execution.error or "")

    res_oom = collect_execution_outputs(
        outcome=_sample_outcome(execution_id="exec-oom", oom_killed=True, exit_code=137),
        out_dir=out_dir,
        version_id="v1",
        expected_cells=expected,
        environment=_sample_env(),
        run_timeout_seconds=180,
        staging_root=staging_root,
    )
    assert res_oom.execution.status == "failed"
    assert res_oom.execution.completed_code_cells == 0
    assert [c.status for c in res_oom.execution.cells] == ["not_run"]
    assert "OOMKilled" in (res_oom.execution.error or "")

    res_nz = collect_execution_outputs(
        outcome=_sample_outcome(execution_id="exec-nz", exit_code=2, stderr_tail="kernel died"),
        out_dir=out_dir,
        version_id="v1",
        expected_cells=expected,
        environment=_sample_env(),
        run_timeout_seconds=180,
        staging_root=staging_root,
    )
    assert res_nz.execution.status == "error"
    assert res_nz.execution.completed_code_cells == 0
    assert [c.status for c in res_nz.execution.cells] == ["not_run"]
    assert "exited with code 2" in (res_nz.execution.error or "")

    # Valid partial progress (cell 0 passed, cell 1 failed/timeout) is preserved on host timeout
    expected_two = [
        ExpectedCodeCell(cell_index=0, cell_id="c1", has_explicit_id=True),
        ExpectedCodeCell(cell_index=1, cell_id="c2", has_explicit_id=True),
    ]
    (out_dir / "result.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "status": "timeout",
                "duration_ms": 5000,
                "total_code_cells": 2,
                "completed_code_cells": 1,
                "failed_cell_index": 1,
                "failed_cell_id": "c2",
                "error": "CellTimeoutError",
                "cells": [
                    {"cell_index": 0, "cell_id": "c1", "status": "passed", "duration_ms": 100, "error": None, "output_excerpt": "ok"},
                    {"cell_index": 1, "cell_id": "c2", "status": "failed", "duration_ms": 4900, "error": "CellTimeoutError", "output_excerpt": None},
                ],
            }
        ),
        encoding="utf-8",
    )
    res_partial = collect_execution_outputs(
        outcome=_sample_outcome(execution_id="exec-partial-to", timed_out=True, exit_code=137),
        out_dir=out_dir,
        version_id="v1",
        expected_cells=expected_two,
        environment=_sample_env(),
        run_timeout_seconds=5,
        staging_root=staging_root,
    )
    assert res_partial.execution.status == "timeout"
    assert res_partial.execution.completed_code_cells == 1
    assert res_partial.execution.failed_cell_id == "c2"
    assert [c.status for c in res_partial.execution.cells] == ["passed", "failed"]


def test_collect_maps_nbformat_44_cells_without_explicit_ids(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    staging_root = tmp_path / "staging"

    # Runner saw cell_id=None for nbformat 4.4 cells (index 0 markdown, index 1 code, index 2 code)
    (out_dir / "result.json").write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "status": "failed",
                "duration_ms": 55,
                "total_code_cells": 2,
                "completed_code_cells": 1,
                "failed_cell_index": 2,
                "failed_cell_id": None,
                "error": "NameError: name 'y' is not defined",
                "cells": [
                    {
                        "cell_index": 1,
                        "cell_id": None,
                        "status": "passed",
                        "duration_ms": 30,
                        "error": None,
                        "output_excerpt": "1",
                    },
                    {
                        "cell_index": 2,
                        "cell_id": None,
                        "status": "failed",
                        "duration_ms": 25,
                        "error": "NameError: name 'y' is not defined",
                        "output_excerpt": None,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    expected = [
        ExpectedCodeCell(cell_index=1, cell_id="cell-1", has_explicit_id=False),
        ExpectedCodeCell(cell_index=2, cell_id="cell-2", has_explicit_id=False),
    ]
    res = collect_execution_outputs(
        outcome=_sample_outcome(execution_id="exec-44"),
        out_dir=out_dir,
        version_id="v1",
        expected_cells=expected,
        environment=_sample_env(),
        run_timeout_seconds=180,
        staging_root=staging_root,
    )
    assert res.execution.status == "failed"
    assert res.execution.failed_cell_id == "cell-2"
    assert [c.cell_id for c in res.execution.cells] == ["cell-1", "cell-2"]


def test_cleanup_stale_artifact_staging_respects_ttl(tmp_path: Path) -> None:
    staging_root = tmp_path / "staging"
    old_dir = staging_root / "exec-old"
    fresh_dir = staging_root / "exec-fresh"
    old_dir.mkdir(parents=True)
    fresh_dir.mkdir(parents=True)
    (old_dir / "logs.json").write_text("{}", encoding="utf-8")
    (fresh_dir / "logs.json").write_text("{}", encoding="utf-8")

    stale_ts = 1000.0
    os.utime(old_dir, (stale_ts, stale_ts))

    removed = cleanup_stale_artifact_staging(staging_root=staging_root, ttl_seconds=60)
    assert removed == 1
    assert not old_dir.exists()
    assert fresh_dir.exists()

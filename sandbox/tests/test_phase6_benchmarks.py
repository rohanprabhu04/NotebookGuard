"""Phase 6 benchmark validation and evaluation harness tests."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import nbformat
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.engines.parser import parse_notebook_bytes
from app.schemas.dtos import (
    AIContext,
    AIProposal,
    AIResult,
    CellResult,
    Environment,
    Execution,
    ExecutionControllerResult,
    ReplaceCellOperation,
    ResourceRef,
    Version,
)

from benchmarks import evaluation


def _docker_available() -> bool:
    try:
        res = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def test_all_35_benchmark_fixtures_are_valid_and_consistent() -> None:
    fixtures = evaluation.load_benchmark_fixtures()
    assert len(fixtures) >= 30

    for fx in fixtures:
        nb_node = nbformat.reads(fx.notebook_bytes.decode("utf-8"), as_version=4)
        nbformat.validate(nb_node)
        parsed = parse_notebook_bytes(fx.notebook_bytes)
        gt = fx.ground_truth

        assert gt["notebook_path"] == f"benchmarks/notebooks/{fx.fixture_id}.ipynb"
        assert parsed.code_cells == gt["expected_baseline_execution"]["total_code_cells"]
        cell_ids = {c.cell_id for c in parsed.cells}

        failed_cid = gt["expected_baseline_execution"]["failed_cell_id"]
        if failed_cid is not None:
            assert failed_cid in cell_ids
        for iss in gt["expected_issues"]:
            if iss.get("cell_id") is not None:
                assert iss["cell_id"] in cell_ids
        for sf in gt["supporting_files"]:
            assert (REPO_ROOT / sf["source_path"]).is_file()
            staged = sf["staged_relative_path"]
            assert staged == "requirements.txt" or staged.startswith("data/")


def test_benchmark_evaluation_no_docker_records_explicit_denominators(tmp_path: Path) -> None:
    report = evaluation.run_benchmark_evaluation(
        workflows=["manual", "deterministic", "notebookguard"],
        use_docker=False,
        allow_ai=False,
        manual_log={
            "01_working": {
                "tp": 0,
                "fp": 0,
                "fn": 0,
                "attempted_runs": 1,
                "successful_runs": 1,
                "elapsed_seconds": 12.5,
            }
        },
    )

    assert report["config"]["fixture_count"] >= 30
    assert report["config"]["docker_available"] is False

    det = report["workflows"]["deterministic"]
    assert det["blocked_runs"] == report["config"]["fixture_count"]
    assert det["successful_runs"]["denominator"] == 0
    assert det["successful_runs"]["value"] is None
    assert det["tp"] > 0
    assert det["precision"]["denominator"] == det["tp"] + det["fp"]
    assert det["recall"]["denominator"] == det["tp"] + det["fn"]
    assert det["elapsed_seconds"] >= 0.0

    # All clean controls (01, 06..10) must report 0 false positives
    clean_ids = {
        "01_working",
        "06_clean_sklearn_pipeline",
        "07_clean_seaborn_plot",
        "08_clean_pandas_groupby",
        "09_clean_scipy_ttest",
        "10_clean_joblib_roundtrip",
    }
    for row in det["per_fixture"]:
        if row["fixture_id"] in clean_ids:
            assert row["fp"] == 0, f"Clean control {row['fixture_id']} had unexpected FP: {row}"

    # Boundary checks for load_benchmark_fixtures limit
    assert evaluation.load_benchmark_fixtures(limit=0) == []
    with pytest.raises(ValueError, match="non-negative"):
        evaluation.load_benchmark_fixtures(limit=-1)

    man = report["workflows"]["manual"]
    assert man["successful_runs"] == {"numerator": 1, "denominator": 1, "value": 1.0}

    nbg = report["workflows"]["notebookguard"]
    assert nbg["skipped_runs"] > 0

    out_json = tmp_path / "bench_out.json"
    exit_code = evaluation.main(
        ["--workflows", "deterministic", "--limit", "5", "--output-json", str(out_json)]
    )
    assert exit_code == 0
    saved = json.loads(out_json.read_text(encoding="utf-8"))
    assert saved["workflows"]["deterministic"]["fixture_count"] == 5


def test_benchmark_evaluation_counts_verified_repairs_with_mocked_subsystems(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = Environment(
        image_id="sha256:bench",
        python_version="3.11.9",
        platform="linux/amd64",
        packages={"pandas": "2.2.2", "scikit-learn": "1.4.2", "numpy": "1.26.4"},
        network_enabled=False,
        resource_hashes={"data/data.csv": "abc" * 16},
    )

    def fake_get_env(profile: str, **kwargs):
        return env

    def fake_exec(version: Version, files: list[ResourceRef], **kwargs):
        res_hashes = {f.relative_path: f.sha256 for f in files}
        run_env = env.model_copy(update={"resource_hashes": res_hashes})
        if version.parent_version_id is None:
            return ExecutionControllerResult(
                execution=Execution(
                    execution_id="ex-b",
                    version_id=version.version_id,
                    status="failed",
                    duration_ms=20,
                    total_code_cells=2,
                    completed_code_cells=0,
                    failed_cell_id="c04_load",
                    error="FileNotFoundError",
                    cells=[
                        CellResult(cell_id="c04_load", status="failed", duration_ms=20, error="FileNotFoundError", output_excerpt=None),
                        CellResult(cell_id="c04_verify", status="not_run", duration_ms=None, error=None, output_excerpt=None),
                    ],
                    environment=run_env,
                )
            )
        return ExecutionControllerResult(
            execution=Execution(
                execution_id="ex-v2",
                version_id=version.version_id,
                status="passed",
                duration_ms=15,
                total_code_cells=2,
                completed_code_cells=2,
                failed_cell_id=None,
                error=None,
                cells=[
                    CellResult(cell_id="c04_load", status="passed", duration_ms=10, error=None, output_excerpt=None),
                    CellResult(cell_id="c04_verify", status="passed", duration_ms=5, error=None, output_excerpt=None),
                ],
                environment=run_env,
            )
        )

    def fake_ai(ctx: AIContext) -> AIResult:
        hp = next(i for i in ctx.static_findings if i.category == "hardcoded_path")
        cell = next(c for c in ctx.cells if c.cell_id == hp.cell_id)
        return AIResult(
            status="completed",
            summary="Fix path",
            proposals=[
                AIProposal(
                    existing_issue_id=hp.issue_id,
                    category="hardcoded_path",
                    cell_id=hp.cell_id,
                    severity="high",
                    message="Use data/data.csv",
                    evidence=[],
                    explanation="Use staged file",
                    assumptions=[],
                    operations=[
                        ReplaceCellOperation(
                            op="replace_cell",
                            cell_id=hp.cell_id,
                            expected_source_sha256="x",
                            replacement_source=cell.source.replace(
                                "C:/Users/Alice/Documents/data.csv", "data/data.csv"
                            ),
                        )
                    ],
                )
            ],
            warnings=[],
            usage=None,
        )

    monkeypatch.setattr(evaluation, "get_environment", fake_get_env)
    monkeypatch.setattr(evaluation, "execute_version", fake_exec)
    monkeypatch.setattr(evaluation.ai_engine, "analyze", fake_ai)

    report = evaluation.run_benchmark_evaluation(
        workflows=["notebookguard"],
        use_docker=True,
        allow_ai=True,
        fixture_ids=["04_hardcoded_path"],
    )
    nbg = report["workflows"]["notebookguard"]
    assert nbg["tp"] == 1
    assert nbg["accepted_repairs"] == {"numerator": 1, "denominator": 1, "value": 1.0}
    assert nbg["verified_repairs"] == {"numerator": 1, "denominator": 1, "value": 1.0}
    assert nbg["successful_runs"] == {"numerator": 1, "denominator": 2, "value": 0.5}

    # Mixed valid + invalid syntax proposals: per-repair filtering still accepts & verifies the valid one
    def fake_ai_mixed(ctx: AIContext) -> AIResult:
        res = fake_ai(ctx)
        bad_prop = AIProposal(
            existing_issue_id=None,
            category="other",
            cell_id="c04_verify",
            severity="low",
            message="Bad syntax proposal",
            evidence=[],
            explanation="Broken",
            assumptions=[],
            operations=[
                ReplaceCellOperation(
                    op="replace_cell",
                    cell_id="c04_verify",
                    expected_source_sha256="x",
                    replacement_source="def broken(:",
                )
            ],
        )
        return res.model_copy(update={"proposals": [*res.proposals, bad_prop]})

    monkeypatch.setattr(evaluation.ai_engine, "analyze", fake_ai_mixed)
    mixed_report = evaluation.run_benchmark_evaluation(
        workflows=["notebookguard"],
        use_docker=True,
        allow_ai=True,
        fixture_ids=["04_hardcoded_path"],
    )
    mixed_nbg = mixed_report["workflows"]["notebookguard"]
    assert mixed_nbg["accepted_repairs"] == {"numerator": 1, "denominator": 2, "value": 0.5}
    assert mixed_nbg["verified_repairs"] == {"numerator": 1, "denominator": 1, "value": 1.0}

    # Infrastructure status == 'error' counts as blocked_runs, not attempted_runs
    def fake_exec_infra_error(version: Version, files: list[ResourceRef], **kwargs):
        return ExecutionControllerResult(
            execution=Execution(
                execution_id="ex-err",
                version_id=version.version_id,
                status="error",
                duration_ms=0,
                total_code_cells=2,
                completed_code_cells=0,
                failed_cell_id=None,
                error="Container daemon crashed",
                cells=[],
                environment=None,
            )
        )

    monkeypatch.setattr(evaluation, "execute_version", fake_exec_infra_error)
    err_report = evaluation.run_benchmark_evaluation(
        workflows=["deterministic"],
        use_docker=True,
        fixture_ids=["01_working"],
    )
    assert err_report["workflows"]["deterministic"]["blocked_runs"] == 1
    assert err_report["workflows"]["deterministic"]["successful_runs"]["denominator"] == 0


@pytest.mark.docker
def test_benchmark_evaluation_live_docker_on_core_five() -> None:
    if not _docker_available():
        pytest.skip("Docker daemon is unavailable")

    report = evaluation.run_benchmark_evaluation(
        workflows=["manual", "deterministic", "notebookguard"],
        use_docker=True,
        allow_ai=False,
        fixture_ids=[
            "01_working",
            "02_undefined_variable",
            "03_wrong_order",
            "04_hardcoded_path",
            "05_missing_dependency",
            "10_clean_joblib_roundtrip",
        ],
    )
    assert report["config"]["docker_available"] is True
    det = report["workflows"]["deterministic"]
    assert det["blocked_runs"] == 0
    assert det["successful_runs"] == {"numerator": 2, "denominator": 6, "value": 0.3333}
    assert det["tp"] == 4
    assert det["fn"] == 0
    joblib_row = next(r for r in det["per_fixture"] if r["fixture_id"] == "10_clean_joblib_roundtrip")
    assert joblib_row["execution_status"] == "passed"
    assert joblib_row["fp"] == 0

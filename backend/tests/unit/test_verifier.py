"""Unit tests for independent execution verifier (Owner: Member 4)."""

from __future__ import annotations

import pytest

from app.engines.report_builder import _derive_issue_status_for_report
from app.schemas.dtos import (
    CellResult,
    Environment,
    Execution,
    ExecutionStatus,
    Issue,
    Repair,
    ReplaceCellOperation,
)
from app.verification.verifier import verify


def _make_env(
    *,
    image_id: str = "sha256:img-v1",
    python_version: str = "3.11.9",
    packages: dict[str, str] | None = None,
    resource_hashes: dict[str, str] | None = None,
    network_enabled: bool = False,
) -> Environment:
    return Environment(
        image_id=image_id,
        python_version=python_version,
        platform="linux/amd64",
        packages=packages if packages is not None else {"numpy": "1.26.4", "pandas": "2.2.2", "scikit-learn": "1.4.2"},
        network_enabled=network_enabled,
        resource_hashes=resource_hashes if resource_hashes is not None else {},
    )


def _make_execution(
    *,
    execution_id: str = "ex-1",
    version_id: str = "v2",
    status: ExecutionStatus = "passed",
    duration_ms: int | None = 120,
    total_code_cells: int = 2,
    completed_code_cells: int = 2,
    failed_cell_id: str | None = None,
    error: str | None = None,
    cells: list[CellResult] | None = None,
    environment: Environment | None = None,
    include_env: bool = True,
) -> Execution:
    env = environment if environment is not None else (_make_env() if include_env else None)
    if cells is None:
        cells = [
            CellResult(cell_id="c1", status="passed", duration_ms=50, error=None, output_excerpt=None),
            CellResult(cell_id="c2", status="passed", duration_ms=70, error=None, output_excerpt=None),
        ]
    return Execution(
        execution_id=execution_id,
        version_id=version_id,
        status=status,
        duration_ms=duration_ms,
        total_code_cells=total_code_cells,
        completed_code_cells=completed_code_cells,
        failed_cell_id=failed_cell_id,
        error=error,
        cells=cells,
        environment=env,
    )


def _make_issue(
    *,
    issue_id: str = "iss-1",
    version_id: str = "v1",
    category: str = "hardcoded_path",
    cell_id: str | None = "c1",
    severity: str = "high",
    status: str = "confirmed_failure",
    source: str = "static",
    message: str = "Machine-specific hardcoded path 'C:/Users/Alice/data.csv' will not resolve in the sandbox.",
    evidence: list[str] | None = None,
) -> Issue:
    return Issue(
        issue_id=issue_id,
        analysis_id="an-1",
        version_id=version_id,
        category=category,  # type: ignore[arg-type]
        cell_id=cell_id,
        cell_index=0 if cell_id else None,
        severity=severity,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        source=source,  # type: ignore[arg-type]
        message=message,
        evidence=evidence if evidence is not None else [],
        explanation=None,
        repair_ids=[],
    )


def _make_repair(
    *,
    repair_id: str = "rep-1",
    issue_id: str = "iss-1",
    version_id: str = "v1",
    applied_version_id: str | None = "v2",
    decision: str = "accepted",
    cell_id: str = "c1",
    replacement_source: str = "df = pd.read_csv('data/data.csv')",
) -> Repair:
    return Repair(
        repair_id=repair_id,
        issue_id=issue_id,
        version_id=version_id,
        operations=[
            ReplaceCellOperation(
                op="replace_cell",
                cell_id=cell_id,
                expected_source_sha256="abc",
                replacement_source=replacement_source,
            )
        ],
        explanation="Use staged relative path",
        assumptions=[],
        decision=decision,  # type: ignore[arg-type]
        applied_version_id=applied_version_id,
    )


def test_passed_execution_with_baseline_parity_and_repaired_hardcoded_path():
    env = _make_env(resource_hashes={"data/data.csv": "deadbeef" * 8})
    baseline = _make_execution(
        execution_id="ex-base",
        version_id="v1",
        status="failed",
        total_code_cells=2,
        completed_code_cells=0,
        failed_cell_id="c1",
        error="FileNotFoundError: C:/Users/Alice/data.csv",
        cells=[
            CellResult(cell_id="c1", status="failed", duration_ms=30, error="FileNotFoundError", output_excerpt=None),
            CellResult(cell_id="c2", status="not_run", duration_ms=None, error=None, output_excerpt=None),
        ],
        environment=env,
    )
    target = _make_execution(execution_id="ex-v2", version_id="v2", status="passed", environment=env)
    issue = _make_issue(
        issue_id="iss-hp",
        category="hardcoded_path",
        cell_id="c1",
        evidence=["Cell 1 line 1: 'C:/Users/Alice/data.csv'", "Matching uploaded file staged at 'data/data.csv'"],
    )
    repair = _make_repair(issue_id="iss-hp", applied_version_id="v2")

    verif = verify(target, baseline, [issue], [repair], analysis_id="an-1")

    assert verif.execution_reproducibility == "passed"
    assert verif.scientific_result_reproducibility == "not_tested"
    assert verif.baseline_execution_id == "ex-base"

    clean_chk = next(c for c in verif.checks if c.name == "Clean execution")
    assert clean_chk.status == "passed"
    assert clean_chk.issue_id is None
    assert any("2/2" in ev for ev in clean_chk.evidence)

    parity_chk = next(c for c in verif.checks if "parity" in c.name.lower())
    assert parity_chk.status == "passed"
    assert parity_chk.issue_id is None

    hp_chk = next(c for c in verif.checks if c.issue_id == "iss-hp")
    assert hp_chk.status == "passed"
    assert _derive_issue_status_for_report(issue, target, verif).status == "resolved"


@pytest.mark.parametrize("status", ["failed", "timeout"])
def test_failed_and_timeout_executions_report_failed_and_not_run_never_passes(status: ExecutionStatus):
    ex = _make_execution(
        execution_id="ex-fail",
        version_id="v2",
        status=status,
        total_code_cells=2,
        completed_code_cells=1,
        failed_cell_id="c1",
        error="TimeoutError" if status == "timeout" else "NameError: x",
        cells=[
            CellResult(cell_id="c1", status="failed", duration_ms=60000, error="Error", output_excerpt=None),
            CellResult(cell_id="c2", status="not_run", duration_ms=None, error=None, output_excerpt=None),
        ],
    )
    iss_c1 = _make_issue(issue_id="iss-c1", category="undefined_variable", cell_id="c1", message="Undefined 'x'")
    iss_c2 = _make_issue(issue_id="iss-c2", category="execution_order", cell_id="c2", status="potential", message="Out of order")

    verif = verify(ex, None, [iss_c1, iss_c2], [])
    assert verif.execution_reproducibility == "failed"
    assert verif.scientific_result_reproducibility == "not_tested"

    chk1 = next(c for c in verif.checks if c.issue_id == "iss-c1")
    chk2 = next(c for c in verif.checks if c.issue_id == "iss-c2")
    assert chk1.status == "failed"
    assert chk2.status == "not_tested"
    assert _derive_issue_status_for_report(iss_c1, ex, verif).status == "confirmed_failure"
    assert _derive_issue_status_for_report(iss_c2, ex, verif).status == "not_tested"


@pytest.mark.parametrize("status", ["blocked", "error", "queued", "running"])
def test_non_executed_statuses_report_not_tested(status: ExecutionStatus):
    ex = _make_execution(
        execution_id="ex-blocked",
        version_id="v2",
        status=status,
        total_code_cells=1,
        completed_code_cells=0,
        error="Docker unavailable" if status == "blocked" else None,
        cells=[],
        include_env=False,
    )
    issue = _make_issue(issue_id="iss-1", category="hardcoded_path", cell_id="c1")
    repair = _make_repair(issue_id="iss-1", applied_version_id="v2")

    verif = verify(ex, None, [issue], [repair])
    assert verif.execution_reproducibility == "not_tested"
    assert verif.scientific_result_reproducibility == "not_tested"
    assert next(c for c in verif.checks if c.name == "Clean execution").status == "not_tested"
    assert next(c for c in verif.checks if c.issue_id == "iss-1").status == "not_tested"


def test_passed_status_without_environment_or_incomplete_cells_does_not_pass():
    ex_no_env = _make_execution(status="passed", include_env=False)
    v_no_env = verify(ex_no_env, None, [], [])
    assert v_no_env.execution_reproducibility == "not_tested"

    ex_incomplete = _make_execution(status="passed", total_code_cells=2, completed_code_cells=1)
    v_incomplete = verify(ex_incomplete, None, [], [])
    assert v_incomplete.execution_reproducibility == "not_tested"


def test_environment_and_resource_hash_mismatch_vs_baseline_surfaces_in_parity_check():
    base_env = _make_env(
        image_id="sha256:old-img",
        python_version="3.11.8",
        resource_hashes={"data/data.csv": "aaa111"},
    )
    new_env = _make_env(
        image_id="sha256:new-img",
        python_version="3.11.9",
        resource_hashes={"data/data.csv": "bbb222", "data/extra.csv": "ccc333"},
    )
    baseline = _make_execution(execution_id="ex-base", version_id="v1", status="failed", environment=base_env)
    target = _make_execution(execution_id="ex-new", version_id="v2", status="passed", environment=new_env)

    verif = verify(target, baseline, [], [])
    assert verif.execution_reproducibility == "passed"
    parity = next(c for c in verif.checks if "parity" in c.name.lower())
    assert parity.status == "failed"
    joined = "\n".join(parity.evidence)
    assert "Image ID mismatch" in joined
    assert "Python version mismatch" in joined
    assert "data/extra.csv" in joined
    assert "data/data.csv" in joined


def test_missing_resource_stays_unresolved_when_absent_from_resource_hashes():
    env_empty = _make_env(resource_hashes={})
    ex = _make_execution(status="passed", environment=env_empty)
    issue = _make_issue(
        issue_id="iss-mr",
        category="missing_resource",
        cell_id="c1",
        status="potential",
        message="Referenced resource 'data/missing.csv' was not found among uploaded supporting files.",
        evidence=["Cell 1 line 1: 'data/missing.csv'"],
    )

    verif = verify(ex, None, [issue], [])
    mr_chk = next(c for c in verif.checks if c.issue_id == "iss-mr")
    assert mr_chk.status == "failed"
    assert _derive_issue_status_for_report(issue, ex, verif).status != "resolved"


def test_missing_dependency_checks_packages_and_applied_repairs():
    env = _make_env(packages={"scikit-learn": "1.4.2", "pandas": "2.2.2"})
    ex = _make_execution(status="passed", version_id="v2", environment=env)

    iss_missing = _make_issue(
        issue_id="iss-xgb",
        category="missing_dependency",
        cell_id="c1",
        severity="high",
        message="Package 'xgboost' (imported as 'xgboost') is missing from the target sandbox environment.",
        evidence=["Cell 1 line 1: import xgboost", "Target image lacks 'xgboost'"],
    )
    # Without repair, xgboost is still missing from packages -> failed
    verif_unrepaired = verify(ex, None, [iss_missing], [])
    assert next(c for c in verif_unrepaired.checks if c.issue_id == "iss-xgb").status == "failed"

    # With applied repair replacing import xgboost -> scikit-learn, cell passed -> passed
    repair = _make_repair(
        issue_id="iss-xgb",
        applied_version_id="v2",
        replacement_source="from sklearn.ensemble import GradientBoostingClassifier",
    )
    verif_repaired = verify(ex, None, [iss_missing], [repair])
    assert next(c for c in verif_repaired.checks if c.issue_id == "iss-xgb").status == "passed"

    # If package IS installed in env (mapped sklearn -> scikit-learn), check passes even without repair
    iss_sklearn = _make_issue(
        issue_id="iss-sk",
        category="missing_dependency",
        cell_id="c2",
        severity="medium",
        message="Imported module 'sklearn' check.",
        evidence=["Cell 2 line 1: import sklearn"],
    )
    verif_sk = verify(ex, None, [iss_sklearn], [])
    assert next(c for c in verif_sk.checks if c.issue_id == "iss-sk").status == "passed"


def test_randomness_external_resource_and_unsupported_syntax_stay_not_tested():
    ex = _make_execution(status="passed", version_id="v2")
    iss_rand = _make_issue(
        issue_id="iss-rand",
        category="randomness",
        cell_id="c1",
        severity="low",
        status="potential",
        message="Unseeded stochastic call: train_test_split.",
    )
    iss_ext = _make_issue(
        issue_id="iss-ext",
        category="external_resource",
        cell_id="c2",
        severity="medium",
        status="potential",
        message="External URL 'https://example.com/data.csv' may fail.",
    )
    iss_magic = _make_issue(
        issue_id="iss-magic",
        category="unsupported_syntax",
        cell_id="c2",
        severity="low",
        status="potential",
        message="Cell uses non-Python magic '%%bash'.",
    )
    rep_rand = _make_repair(issue_id="iss-rand", applied_version_id="v2", replacement_source="x = 1")
    rep_ext = _make_repair(issue_id="iss-ext", applied_version_id="v2", cell_id="c2", replacement_source="x = 2")
    rep_magic = _make_repair(issue_id="iss-magic", applied_version_id="v2", cell_id="c2", replacement_source="%%bash\necho hi")

    verif = verify(ex, None, [iss_rand, iss_ext, iss_magic], [rep_rand, rep_ext, rep_magic])
    assert next(c for c in verif.checks if c.issue_id == "iss-rand").status == "not_tested"
    assert next(c for c in verif.checks if c.issue_id == "iss-ext").status == "not_tested"
    assert next(c for c in verif.checks if c.issue_id == "iss-magic").status == "not_tested"

    # Unrelated potential issues without applied repair or runtime failure do not emit false resolved checks
    verif_unrepaired = verify(ex, None, [iss_rand, iss_ext, iss_magic], [])
    assert not any(c.issue_id in {"iss-rand", "iss-ext", "iss-magic"} for c in verif_unrepaired.checks)
    assert _derive_issue_status_for_report(iss_rand, ex, verif_unrepaired).status == "potential"


def test_optional_numerical_comparison_integration_and_guard_on_failed_execution():
    ex_pass = _make_execution(status="passed")
    verif_ok = verify(
        ex_pass,
        None,
        [],
        [],
        baseline_metrics={"accuracy": 0.92},
        target_metrics={"accuracy": 0.92},
    )
    assert verif_ok.scientific_result_reproducibility == "passed"
    assert any(c.name == "Numerical result comparison" and c.status == "passed" for c in verif_ok.checks)

    ex_fail = _make_execution(status="failed", completed_code_cells=1, failed_cell_id="c2", error="ZeroDivisionError")
    verif_fail = verify(
        ex_fail,
        None,
        [],
        [],
        baseline_metrics={"accuracy": 0.92},
        target_metrics={"accuracy": 0.92},
    )
    assert verif_fail.execution_reproducibility == "failed"
    assert verif_fail.scientific_result_reproducibility == "not_tested"


def test_execution_count_undefined_variable_and_repaired_syntax_error():
    ex_pass = _make_execution(status="passed", version_id="v2")
    iss_cnt = _make_issue(
        issue_id="iss-cnt",
        category="execution_count",
        cell_id="c2",
        severity="low",
        status="potential",
        message="Non-monotonic saved execution counts.",
    )
    iss_undef = _make_issue(
        issue_id="iss-undef",
        category="undefined_variable",
        cell_id="c1",
        severity="high",
        status="confirmed_failure",
        message="Undefined variable 'x'.",
    )
    iss_syn = _make_issue(
        issue_id="iss-syn",
        category="unsupported_syntax",
        cell_id="c2",
        severity="high",
        status="confirmed_failure",
        message="Python syntax error: invalid syntax",
    )
    rep_syn = _make_repair(
        issue_id="iss-syn",
        applied_version_id="v2",
        cell_id="c2",
        replacement_source="y = 42",
    )

    verif = verify(ex_pass, None, [iss_cnt, iss_undef, iss_syn], [rep_syn])
    assert next(c for c in verif.checks if c.issue_id == "iss-cnt").status == "passed"
    assert next(c for c in verif.checks if c.issue_id == "iss-undef").status == "passed"
    assert next(c for c in verif.checks if c.issue_id == "iss-syn").status == "passed"

    # Partial failure: if the flagged cell itself failed -> failed; if earlier cell passed while later failed -> not_tested
    ex_partial = _make_execution(
        status="failed",
        version_id="v2",
        total_code_cells=2,
        completed_code_cells=1,
        failed_cell_id="c2",
        cells=[
            CellResult(cell_id="c1", status="passed", duration_ms=10, error=None, output_excerpt=None),
            CellResult(cell_id="c2", status="failed", duration_ms=10, error="Err", output_excerpt=None),
        ],
    )
    iss_cnt_c1 = _make_issue(
        issue_id="iss-cnt-c1",
        category="execution_count",
        cell_id="c1",
        severity="low",
        status="potential",
        message="Non-monotonic saved execution counts.",
    )
    verif_partial = verify(ex_partial, None, [iss_cnt, iss_cnt_c1], [])
    assert next(c for c in verif_partial.checks if c.issue_id == "iss-cnt").status == "failed"
    assert next(c for c in verif_partial.checks if c.issue_id == "iss-cnt-c1").status == "not_tested"


def test_orchestrator_verify_execution_uses_real_verifier(test_settings, repo, storage):
    from app.services.orchestrator import Orchestrator

    orch = Orchestrator(test_settings, repo, storage)
    env = _make_env(resource_hashes={"data/data.csv": "abc" * 16})
    ex = _make_execution(status="passed", version_id="v2", environment=env)
    issue = _make_issue(
        issue_id="iss-hp",
        category="hardcoded_path",
        cell_id="c1",
        evidence=["Matching uploaded file staged at 'data/data.csv'"],
    )
    repair = _make_repair(issue_id="iss-hp", applied_version_id="v2")

    verif = orch.verify_execution(ex, None, [issue], [repair], analysis_id="an-1")
    assert verif.execution_reproducibility == "passed"
    assert verif.scientific_result_reproducibility == "not_tested"
    assert any(c.issue_id == "iss-hp" and c.status == "passed" for c in verif.checks)


def test_from_import_line_does_not_treat_imported_symbol_as_package():
    env = _make_env(packages={"scikit-learn": "1.4.2"})
    ex = _make_execution(status="passed", version_id="v1", environment=env)
    iss_from = _make_issue(
        issue_id="iss-from",
        category="missing_dependency",
        cell_id="c1",
        severity="medium",
        status="potential",
        message="Check dependency.",
        evidence=["Cell 1 line 1: from sklearn.model_selection import train_test_split"],
    )
    verif = verify(ex, None, [iss_from], [])
    assert next(c for c in verif.checks if c.issue_id == "iss-from").status == "passed"


def test_multistep_repair_lineage_and_unrepaired_hardcoded_path_and_truncated_cells():
    env = _make_env(
        packages={"scikit-learn": "1.4.2"},
        resource_hashes={"data/data.csv": "abc" * 16},
    )
    iss_xgb = _make_issue(
        issue_id="iss-xgb",
        version_id="v1",
        category="missing_dependency",
        cell_id="c1",
        severity="high",
        status="confirmed_failure",
        message="Package 'xgboost' is missing.",
        evidence=["Target image lacks 'xgboost'"],
    )
    iss_hp = _make_issue(
        issue_id="iss-hp",
        version_id="v2",
        category="hardcoded_path",
        cell_id="c2",
        status="confirmed_failure",
        evidence=["Matching uploaded file staged at 'data/data.csv'"],
    )
    r1 = _make_repair(
        repair_id="rep-1",
        issue_id="iss-xgb",
        version_id="v1",
        applied_version_id="v2",
        cell_id="c1",
        replacement_source="from sklearn.ensemble import GradientBoostingClassifier",
    )
    r2 = _make_repair(
        repair_id="rep-2",
        issue_id="iss-hp",
        version_id="v2",
        applied_version_id="v3",
        cell_id="c2",
        replacement_source="df = pd.read_csv('data/data.csv')",
    )

    # On v3, both r1 (v1->v2) and r2 (v2->v3) are in lineage
    ex_v3 = _make_execution(status="passed", version_id="v3", environment=env)
    verif_v3 = verify(ex_v3, None, [iss_xgb, iss_hp], [r1, r2])
    assert next(c for c in verif_v3.checks if c.issue_id == "iss-xgb").status == "passed"
    assert next(c for c in verif_v3.checks if c.issue_id == "iss-hp").status == "passed"

    # On v1 (baseline), future repairs r1/r2 must NOT count as applied, and unrepaired hardcoded_path must not pass
    ex_v1 = _make_execution(status="passed", version_id="v1", environment=env)
    verif_v1 = verify(ex_v1, None, [iss_xgb, iss_hp], [r1, r2])
    assert next(c for c in verif_v1.checks if c.issue_id == "iss-xgb").status == "failed"
    assert next(c for c in verif_v1.checks if c.issue_id == "iss-hp").status == "not_tested"

    # Truncated cells payload (1 CellResult when total_code_cells=2) must not pass
    ex_trunc = _make_execution(
        status="passed",
        total_code_cells=2,
        completed_code_cells=2,
        cells=[CellResult(cell_id="c1", status="passed", duration_ms=10, error=None, output_excerpt=None)],
        environment=env,
    )
    assert verify(ex_trunc, None, [], []).execution_reproducibility == "not_tested"


"""Benchmark evaluation harness comparing manual, deterministic+exec, and full NotebookGuard (Owner: Member 4)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import ai_engine
from app.config import Settings
from app.engines.parser import parse_notebook_bytes
from app.engines.repair_engine import RepairValidationError, apply_operations_to_cells
from app.engines.static_analyzer import analyze_static
from app.execution.controller import execute_version
from app.execution.environment_manager import (
    SandboxUnavailableError,
    get_environment,
)
from app.schemas.dtos import (
    AIContext,
    AIProposal,
    AIResult,
    Environment,
    Execution,
    FileInfo,
    Issue,
    MoveCellOperation,
    Repair,
    ReplaceCellOperation,
    ResourceRef,
    Version,
)
from app.services.storage_service import (
    StorageService,
    compute_sha256,
    compute_source_sha256,
)
from app.verification.verifier import verify

BENCHMARKS_DIR = REPO_ROOT / "benchmarks"
NOTEBOOKS_DIR = BENCHMARKS_DIR / "notebooks"
GROUND_TRUTH_DIR = BENCHMARKS_DIR / "ground_truth"


@dataclass(frozen=True)
class RatioMetric:
    """Explicit numerator/denominator ratio (never hides zero denominators)."""

    numerator: int
    denominator: int
    value: float | None

    @classmethod
    def from_counts(cls, numerator: int, denominator: int) -> RatioMetric:
        val = round(numerator / denominator, 4) if denominator > 0 else None
        return cls(numerator=numerator, denominator=denominator, value=val)


@dataclass(frozen=True)
class BenchmarkFixture:
    """Loaded benchmark notebook and its ground-truth expectations."""

    fixture_id: str
    notebook_path: Path
    notebook_bytes: bytes
    ground_truth: dict[str, Any]


@dataclass(frozen=True)
class FixtureEvalResult:
    """Single-fixture execution/detection outcome under one workflow."""

    fixture_id: str
    tp: int
    fp: int
    fn: int
    proposed_repairs: int
    accepted_repairs: int
    verified_repairs: int
    attempted_runs: int
    successful_runs: int
    blocked_runs: int
    skipped_runs: int
    execution_status: str
    verification_status: str
    ai_status: str
    elapsed_seconds: float
    notes: str | None = None


@dataclass(frozen=True)
class WorkflowSummary:
    """Aggregate benchmark summary with explicit denominators and elapsed time."""

    workflow: str
    fixture_count: int
    tp: int
    fp: int
    fn: int
    precision: RatioMetric
    recall: RatioMetric
    accepted_repairs: RatioMetric
    verified_repairs: RatioMetric
    successful_runs: RatioMetric
    blocked_runs: int
    skipped_runs: int
    elapsed_seconds: float
    per_fixture: list[FixtureEvalResult]


def load_benchmark_fixtures(
    *,
    notebooks_dir: Path = NOTEBOOKS_DIR,
    ground_truth_dir: Path = GROUND_TRUTH_DIR,
    fixture_ids: list[str] | None = None,
    limit: int | None = None,
) -> list[BenchmarkFixture]:
    """Load and validate all paired benchmark notebooks and ground-truth manifests."""
    if limit is not None:
        if limit < 0:
            raise ValueError(f"limit must be non-negative, got {limit}.")
        if limit == 0:
            return []

    wanted = set(fixture_ids) if fixture_ids else None
    fixtures: list[BenchmarkFixture] = []
    for gt_path in sorted(ground_truth_dir.glob("*.json")):
        gt = json.loads(gt_path.read_text(encoding="utf-8"))
        fid = str(gt["fixture_id"])
        if wanted is not None and fid not in wanted:
            continue
        nb_path = notebooks_dir / f"{fid}.ipynb"
        if not nb_path.is_file():
            raise FileNotFoundError(f"Missing notebook for fixture '{fid}': {nb_path}")
        fixtures.append(
            BenchmarkFixture(
                fixture_id=fid,
                notebook_path=nb_path,
                notebook_bytes=nb_path.read_bytes(),
                ground_truth=gt,
            )
        )
        if limit is not None and len(fixtures) >= limit:
            break
    return fixtures


def _score_issues(
    expected_issues: list[dict[str, Any]], detected_issues: list[Issue]
) -> tuple[int, int, int]:
    expected_keys = {
        (str(item["category"]), item.get("cell_id")) for item in expected_issues
    }
    detected_keys = {(iss.category, iss.cell_id) for iss in detected_issues}
    tp = len(expected_keys & detected_keys)
    fp = len(detected_keys - expected_keys)
    fn = len(expected_keys - detected_keys)
    return tp, fp, fn


def _stage_fixture_files(
    fixture: BenchmarkFixture, storage: StorageService, notebook_id: str, version_id: str
) -> tuple[Version, list[FileInfo], list[ResourceRef]]:
    nb_key = storage.version_notebook_key(notebook_id, version_id)
    storage.write_bytes_atomic(nb_key, fixture.notebook_bytes, overwrite=True)
    version = Version(
        version_id=version_id,
        notebook_id=notebook_id,
        parent_version_id=None,
        sha256=compute_sha256(fixture.notebook_bytes),
        created_at="2026-12-14T00:00:00Z",
    )

    file_infos: list[FileInfo] = []
    refs: list[ResourceRef] = []
    for idx, sf in enumerate(fixture.ground_truth.get("supporting_files", [])):
        src_path = REPO_ROOT / sf["source_path"]
        data = src_path.read_bytes()
        fid = f"{notebook_id}-f{idx}"
        fkey = storage.resource_key(notebook_id, fid)
        storage.write_bytes_atomic(fkey, data, overwrite=True)
        sha = compute_sha256(data)
        rel = str(sf["staged_relative_path"])
        file_infos.append(
            FileInfo(file_id=fid, relative_path=rel, size_bytes=len(data), sha256=sha)
        )
        refs.append(
            ResourceRef(file_id=fid, relative_path=rel, storage_key=fkey, sha256=sha)
        )
    return version, file_infos, refs


def _materialize_proposals(
    proposals: list[AIProposal],
    cells: list[Any],
    version_id: str,
    analysis_id: str,
) -> list[Repair]:
    cell_map = {c.cell_id: c for c in cells}
    repairs: list[Repair] = []
    for idx, prop in enumerate(proposals):
        if not prop.operations:
            continue
        ops = []
        valid = True
        for op in prop.operations:
            target_cell = cell_map.get(op.cell_id)
            if target_cell is None:
                valid = False
                break
            sha = compute_source_sha256(target_cell.source)
            if isinstance(op, ReplaceCellOperation):
                ops.append(
                    ReplaceCellOperation(
                        op="replace_cell",
                        cell_id=op.cell_id,
                        expected_source_sha256=sha,
                        replacement_source=op.replacement_source,
                    )
                )
            elif isinstance(op, MoveCellOperation):
                if op.before_cell_id not in cell_map:
                    valid = False
                    break
                ops.append(
                    MoveCellOperation(
                        op="move_cell",
                        cell_id=op.cell_id,
                        before_cell_id=op.before_cell_id,
                        expected_source_sha256=sha,
                    )
                )
        if not valid or not ops:
            continue
        repairs.append(
            Repair(
                repair_id=f"{analysis_id}-rep-{idx}",
                issue_id=prop.existing_issue_id or f"{analysis_id}-iss-{idx}",
                version_id=version_id,
                operations=ops,
                explanation=prop.explanation,
                assumptions=list(prop.assumptions),
                decision="accepted",
                applied_version_id=None,
            )
        )
    return repairs


def _execute_in_sandbox(
    version: Version,
    refs: list[ResourceRef],
    *,
    use_docker: bool,
    settings: Settings,
    storage: StorageService,
    execution_id: str,
    staging_root: Path,
) -> tuple[Execution | None, str, int, int, int, int]:
    """Run version in Docker if enabled; return (execution, status, attempted, success, blocked, skipped)."""
    if not use_docker:
        return None, "blocked", 0, 0, 1, 0

    ctrl_res = execute_version(
        version,
        refs,
        profile="cpu-ml",
        execution_id=execution_id,
        settings=settings,
        storage=storage,
        staging_root=staging_root,
    )
    ex = ctrl_res.execution
    if ex.status in ("blocked", "error"):
        return ex, ex.status, 0, 0, 1, 0
    success = 1 if ex.status == "passed" else 0
    return ex, ex.status, 1, success, 0, 0


def _merge_runtime_issues(
    *,
    analysis_id: str,
    version_id: str,
    cells: list[Any],
    static_issues: list[Issue],
    execution: Execution | None,
) -> list[Issue]:
    """Confirm matching static findings or record runtime failure issues from execution."""
    if execution is None or execution.status not in ("failed", "timeout"):
        return static_issues

    failed_cid = execution.failed_cell_id
    cell_by_id = {c.cell_id: c for c in cells}
    failed_cell = cell_by_id.get(failed_cid) if failed_cid else None
    err_text = execution.error or f"Execution ended with status '{execution.status}'"

    updated: list[Issue] = []
    matched = False
    for iss in static_issues:
        if failed_cid is not None and iss.cell_id == failed_cid:
            matched = True
            updated.append(
                iss.model_copy(
                    update={
                        "status": "confirmed_failure",
                        "evidence": list(iss.evidence) + [f"Runtime failure: {err_text}"],
                    }
                )
            )
        else:
            updated.append(iss)

    if not matched:
        lower_err = err_text.lower()
        category = "other"
        if "nameerror" in lower_err:
            category = "undefined_variable"
        elif "filenotfounderror" in lower_err:
            category = "missing_resource"
        elif "modulenotfounderror" in lower_err or "importerror" in lower_err:
            category = "missing_dependency"
        elif "syntaxerror" in lower_err:
            category = "unsupported_syntax"

        updated.append(
            Issue(
                issue_id=f"{analysis_id}-runtime",
                analysis_id=analysis_id,
                version_id=version_id,
                category=category,  # type: ignore[arg-type]
                cell_id=failed_cid,
                cell_index=failed_cell.cell_index if failed_cell else None,
                severity="high",
                status="confirmed_failure",
                source="runtime",
                message=f"Baseline execution failed: {err_text}",
                evidence=[err_text],
                explanation=None,
                repair_ids=[],
            )
        )
    return updated


def _eval_manual_fixture(
    fixture: BenchmarkFixture,
    *,
    use_docker: bool,
    settings: Settings,
    storage: StorageService,
    staging_root: Path,
    manual_entry: dict[str, Any] | None,
) -> FixtureEvalResult:
    t0 = time.monotonic()
    nb_id = f"manual-{fixture.fixture_id}"
    version, _, refs = _stage_fixture_files(fixture, storage, nb_id, "v1")
    expected_issues = fixture.ground_truth.get("expected_issues", [])

    if manual_entry is not None:
        # Use explicitly recorded human manual debugging log if provided
        elapsed = float(manual_entry.get("elapsed_seconds", 0.0))
        tp = int(manual_entry.get("tp", 0))
        fp = int(manual_entry.get("fp", 0))
        fn = int(manual_entry.get("fn", max(0, len(expected_issues) - tp)))
        attempted = int(manual_entry.get("attempted_runs", 0))
        successful = int(manual_entry.get("successful_runs", 0))
        blocked = int(manual_entry.get("blocked_runs", 0))
        skipped = int(manual_entry.get("skipped_runs", 0))
        exec_status = str(manual_entry.get("execution_status", "not_tested"))
        return FixtureEvalResult(
            fixture_id=fixture.fixture_id,
            tp=tp,
            fp=fp,
            fn=fn,
            proposed_repairs=int(manual_entry.get("proposed_repairs", 0)),
            accepted_repairs=int(manual_entry.get("accepted_repairs", 0)),
            verified_repairs=int(manual_entry.get("verified_repairs", 0)),
            attempted_runs=attempted,
            successful_runs=successful,
            blocked_runs=blocked,
            skipped_runs=skipped,
            execution_status=exec_status,
            verification_status=str(manual_entry.get("verification_status", "not_tested")),
            ai_status="skipped",
            elapsed_seconds=round(elapsed, 4),
            notes="Loaded from recorded manual log.",
        )

    # Unassisted raw execution baseline (no static checks, no AI)
    _, exec_status, attempted, success, blocked, skipped = _execute_in_sandbox(
        version,
        refs,
        use_docker=use_docker,
        settings=settings,
        storage=storage,
        execution_id=f"ex-man-{fixture.fixture_id}",
        staging_root=staging_root,
    )
    elapsed = round(time.monotonic() - t0, 4)
    return FixtureEvalResult(
        fixture_id=fixture.fixture_id,
        tp=0,
        fp=0,
        fn=len(expected_issues),
        proposed_repairs=0,
        accepted_repairs=0,
        verified_repairs=0,
        attempted_runs=attempted,
        successful_runs=success,
        blocked_runs=blocked,
        skipped_runs=skipped,
        execution_status=exec_status,
        verification_status="not_tested",
        ai_status="skipped",
        elapsed_seconds=elapsed,
        notes="Unassisted baseline execution (no manual log provided).",
    )


def _eval_deterministic_fixture(
    fixture: BenchmarkFixture,
    *,
    use_docker: bool,
    settings: Settings,
    storage: StorageService,
    staging_root: Path,
    env_cache: Environment | None,
) -> FixtureEvalResult:
    t0 = time.monotonic()
    nb_id = f"det-{fixture.fixture_id}"
    version, file_infos, refs = _stage_fixture_files(fixture, storage, nb_id, "v1")
    parsed = parse_notebook_bytes(fixture.notebook_bytes)
    issues = analyze_static(
        parsed.cells,
        file_infos,
        env_cache,
        analysis_id=f"an-det-{fixture.fixture_id}",
        version_id=version.version_id,
    )
    tp, fp, fn = _score_issues(fixture.ground_truth.get("expected_issues", []), issues)

    ex, exec_status, attempted, success, blocked, skipped = _execute_in_sandbox(
        version,
        refs,
        use_docker=use_docker,
        settings=settings,
        storage=storage,
        execution_id=f"ex-det-{fixture.fixture_id}",
        staging_root=staging_root,
    )
    verif_status = "not_tested"
    if ex is not None:
        verif = verify(ex, None, issues, [], analysis_id=f"an-det-{fixture.fixture_id}")
        verif_status = verif.execution_reproducibility

    return FixtureEvalResult(
        fixture_id=fixture.fixture_id,
        tp=tp,
        fp=fp,
        fn=fn,
        proposed_repairs=0,
        accepted_repairs=0,
        verified_repairs=0,
        attempted_runs=attempted,
        successful_runs=success,
        blocked_runs=blocked,
        skipped_runs=skipped,
        execution_status=exec_status,
        verification_status=verif_status,
        ai_status="skipped",
        elapsed_seconds=round(time.monotonic() - t0, 4),
    )


def _eval_notebookguard_fixture(
    fixture: BenchmarkFixture,
    *,
    use_docker: bool,
    allow_ai: bool,
    settings: Settings,
    storage: StorageService,
    staging_root: Path,
    env_cache: Environment | None,
) -> FixtureEvalResult:
    t0 = time.monotonic()
    nb_id = f"nbg-{fixture.fixture_id}"
    version, file_infos, refs = _stage_fixture_files(fixture, storage, nb_id, "v1")
    parsed = parse_notebook_bytes(fixture.notebook_bytes)
    analysis_id = f"an-nbg-{fixture.fixture_id}"

    issues = analyze_static(
        parsed.cells,
        file_infos,
        env_cache,
        analysis_id=analysis_id,
        version_id=version.version_id,
    )

    base_ex, base_status, attempted, success, blocked, skipped = _execute_in_sandbox(
        version,
        refs,
        use_docker=use_docker,
        settings=settings,
        storage=storage,
        execution_id=f"ex-nbg-base-{fixture.fixture_id}",
        staging_root=staging_root,
    )
    issues = _merge_runtime_issues(
        analysis_id=analysis_id,
        version_id=version.version_id,
        cells=parsed.cells,
        static_issues=issues,
        execution=base_ex,
    )

    ai_res: AIResult = ai_engine.analyze(
        AIContext(
            notebook_id=nb_id,
            version_id=version.version_id,
            cells=parsed.cells,
            static_findings=issues,
            available_files=file_infos,
            environment=env_cache,
            execution=base_ex,
            prior_repairs=[],
            allow_ai=allow_ai,
        )
    )

    tp, fp, fn = _score_issues(fixture.ground_truth.get("expected_issues", []), issues)

    repairs = _materialize_proposals(
        ai_res.proposals, parsed.cells, version.version_id, analysis_id
    )
    proposed = len(repairs)
    accepted = 0
    verified = 0
    final_ex = base_ex
    final_status = base_status
    verif_status = "not_tested"

    valid_repairs: list[Repair] = []
    if repairs:
        try:
            applied = apply_operations_to_cells(
                version,
                parsed.cells,
                repairs,
                original_raw_bytes=fixture.notebook_bytes,
            )
            valid_repairs = repairs
        except RepairValidationError:
            # Fall back to per-repair filtering so one invalid proposal does not discard valid ones.
            kept: list[Repair] = []
            for rep in repairs:
                candidate = [*kept, rep]
                try:
                    applied = apply_operations_to_cells(
                        version,
                        parsed.cells,
                        candidate,
                        original_raw_bytes=fixture.notebook_bytes,
                    )
                    kept = candidate
                except RepairValidationError:
                    continue
            valid_repairs = kept

    if valid_repairs:
        applied = apply_operations_to_cells(
            version,
            parsed.cells,
            valid_repairs,
            original_raw_bytes=fixture.notebook_bytes,
        )
        accepted = len(valid_repairs)
        v2_id = "v2"
        repairs = [
            r.model_copy(update={"applied_version_id": v2_id}) for r in valid_repairs
        ]
        v2_key = storage.version_notebook_key(nb_id, v2_id)
        storage.write_bytes_atomic(v2_key, applied.notebook_bytes, overwrite=True)
        v2 = Version(
            version_id=v2_id,
            notebook_id=nb_id,
            parent_version_id=version.version_id,
            sha256=applied.notebook_sha256,
            created_at="2026-12-14T00:00:00Z",
        )
        ex2, st2, att2, suc2, blk2, skp2 = _execute_in_sandbox(
            v2,
            refs,
            use_docker=use_docker,
            settings=settings,
            storage=storage,
            execution_id=f"ex-nbg-v2-{fixture.fixture_id}",
            staging_root=staging_root,
        )
        attempted += att2
        success += suc2
        blocked += blk2
        skipped += skp2
        final_ex = ex2 or base_ex
        final_status = st2
    elif fixture.ground_truth.get("repairable") and fixture.ground_truth.get("expected_issues"):
        # Post-repair verification run skipped when no valid repair was applied
        skipped += 1

    if final_ex is not None:
        verif = verify(final_ex, base_ex, issues, repairs, analysis_id=analysis_id)
        verif_status = verif.execution_reproducibility
        passed_issue_ids = {
            c.issue_id
            for c in verif.checks
            if c.issue_id is not None and c.status == "passed"
        }
        verified = sum(
            1
            for r in repairs
            if r.applied_version_id is not None and r.issue_id in passed_issue_ids
        )

    return FixtureEvalResult(
        fixture_id=fixture.fixture_id,
        tp=tp,
        fp=fp,
        fn=fn,
        proposed_repairs=proposed,
        accepted_repairs=accepted,
        verified_repairs=verified,
        attempted_runs=attempted,
        successful_runs=success,
        blocked_runs=blocked,
        skipped_runs=skipped,
        execution_status=final_status,
        verification_status=verif_status,
        ai_status=ai_res.status,
        elapsed_seconds=round(time.monotonic() - t0, 4),
    )


def _aggregate_workflow(
    workflow: str, results: list[FixtureEvalResult], elapsed_seconds: float
) -> WorkflowSummary:
    tp = sum(r.tp for r in results)
    fp = sum(r.fp for r in results)
    fn = sum(r.fn for r in results)
    proposed = sum(r.proposed_repairs for r in results)
    accepted = sum(r.accepted_repairs for r in results)
    verified = sum(r.verified_repairs for r in results)
    attempted = sum(r.attempted_runs for r in results)
    successful = sum(r.successful_runs for r in results)
    blocked = sum(r.blocked_runs for r in results)
    skipped = sum(r.skipped_runs for r in results)

    return WorkflowSummary(
        workflow=workflow,
        fixture_count=len(results),
        tp=tp,
        fp=fp,
        fn=fn,
        precision=RatioMetric.from_counts(tp, tp + fp),
        recall=RatioMetric.from_counts(tp, tp + fn),
        accepted_repairs=RatioMetric.from_counts(accepted, proposed),
        verified_repairs=RatioMetric.from_counts(verified, accepted),
        successful_runs=RatioMetric.from_counts(successful, attempted),
        blocked_runs=blocked,
        skipped_runs=skipped,
        elapsed_seconds=round(elapsed_seconds, 4),
        per_fixture=results,
    )


def run_benchmark_evaluation(
    *,
    workflows: list[str] | None = None,
    use_docker: bool = False,
    allow_ai: bool = False,
    fixture_ids: list[str] | None = None,
    limit: int | None = None,
    cell_timeout_seconds: int = 30,
    run_timeout_seconds: int = 90,
    manual_log: dict[str, dict[str, Any]] | None = None,
    notebooks_dir: Path = NOTEBOOKS_DIR,
    ground_truth_dir: Path = GROUND_TRUTH_DIR,
) -> dict[str, Any]:
    """Run comparable benchmark evaluations across manual, deterministic, and full NotebookGuard."""
    selected = workflows or ["manual", "deterministic", "notebookguard"]
    fixtures = load_benchmark_fixtures(
        notebooks_dir=notebooks_dir,
        ground_truth_dir=ground_truth_dir,
        fixture_ids=fixture_ids,
        limit=limit,
    )

    with tempfile.TemporaryDirectory(prefix="nbg_bench_") as tmp_str:
        tmp_path = Path(tmp_str)
        settings = Settings(
            database_url=f"sqlite:///{(tmp_path / 'bench.db').as_posix()}",
            storage_root=tmp_path / "storage",
            sandbox_image="notebookguard-sandbox:dev",
            cell_timeout_seconds=cell_timeout_seconds,
            run_timeout_seconds=run_timeout_seconds,
        )
        storage = StorageService(settings.storage_root)
        staging_root = tmp_path / "staging"

        env_cache: Environment | None = None
        docker_ready = use_docker
        if use_docker:
            try:
                env_cache = get_environment("cpu-ml", settings=settings)
            except SandboxUnavailableError:
                docker_ready = False

        summaries: dict[str, Any] = {}
        for wf in selected:
            wf_t0 = time.monotonic()
            wf_results: list[FixtureEvalResult] = []
            for fx in fixtures:
                if wf == "manual":
                    wf_results.append(
                        _eval_manual_fixture(
                            fx,
                            use_docker=docker_ready,
                            settings=settings,
                            storage=storage,
                            staging_root=staging_root,
                            manual_entry=(manual_log or {}).get(fx.fixture_id),
                        )
                    )
                elif wf == "deterministic":
                    wf_results.append(
                        _eval_deterministic_fixture(
                            fx,
                            use_docker=docker_ready,
                            settings=settings,
                            storage=storage,
                            staging_root=staging_root,
                            env_cache=env_cache,
                        )
                    )
                elif wf == "notebookguard":
                    wf_results.append(
                        _eval_notebookguard_fixture(
                            fx,
                            use_docker=docker_ready,
                            allow_ai=allow_ai,
                            settings=settings,
                            storage=storage,
                            staging_root=staging_root,
                            env_cache=env_cache,
                        )
                    )
                else:
                    raise ValueError(f"Unknown benchmark workflow: {wf!r}")
            summary = _aggregate_workflow(wf, wf_results, time.monotonic() - wf_t0)
            summaries[wf] = asdict(summary)

    return {
        "config": {
            "profile": "cpu-ml",
            "use_docker_requested": use_docker,
            "docker_available": docker_ready,
            "allow_ai": allow_ai,
            "cell_timeout_seconds": cell_timeout_seconds,
            "run_timeout_seconds": run_timeout_seconds,
            "fixture_count": len(fixtures),
        },
        "workflows": summaries,
    }


def _format_ratio(m: dict[str, Any]) -> str:
    val = f"{m['value']:.2%}" if m["value"] is not None else "N/A"
    return f"{m['numerator']}/{m['denominator']} ({val})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="NotebookGuard benchmark evaluation harness."
    )
    parser.add_argument(
        "--workflows",
        nargs="+",
        choices=["manual", "deterministic", "notebookguard"],
        default=["manual", "deterministic", "notebookguard"],
    )
    parser.add_argument("--use-docker", action="store_true", default=False)
    parser.add_argument("--allow-ai", action="store_true", default=False)
    parser.add_argument("--fixtures", nargs="*", default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--cell-timeout", type=int, default=30)
    parser.add_argument("--run-timeout", type=int, default=90)
    parser.add_argument("--manual-log", type=Path, default=None)
    parser.add_argument("--output-json", type=Path, default=None)
    args = parser.parse_args(argv)

    manual_data = (
        json.loads(args.manual_log.read_text(encoding="utf-8"))
        if args.manual_log is not None
        else None
    )
    report = run_benchmark_evaluation(
        workflows=args.workflows,
        use_docker=args.use_docker,
        allow_ai=args.allow_ai,
        fixture_ids=args.fixtures or None,
        limit=args.limit,
        cell_timeout_seconds=args.cell_timeout,
        run_timeout_seconds=args.run_timeout,
        manual_log=manual_data,
    )

    if args.output_json is not None:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(json.dumps(report, indent=2), encoding="utf-8")

    for name, wf in report["workflows"].items():
        print(
            f"[{name}] fixtures={wf['fixture_count']} "
            f"TP={wf['tp']} FP={wf['fp']} FN={wf['fn']} "
            f"precision={_format_ratio(wf['precision'])} "
            f"recall={_format_ratio(wf['recall'])} "
            f"accepted={_format_ratio(wf['accepted_repairs'])} "
            f"verified={_format_ratio(wf['verified_repairs'])} "
            f"runs={_format_ratio(wf['successful_runs'])} "
            f"blocked={wf['blocked_runs']} skipped={wf['skipped_runs']} "
            f"elapsed={wf['elapsed_seconds']}s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

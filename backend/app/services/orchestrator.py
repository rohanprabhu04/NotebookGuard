"""Workflow orchestration service coordinating analysis, execution, verification, and repair rounds (Owner: Member 2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from app import ai_engine, execution as execution_pkg, verification as verification_pkg
from app.config import Settings
from app.database.repository import ConflictError, NotFoundError, Repository, new_uuid
from app.engines.static_analyzer import analyze_static
from app.schemas.dtos import (
    AIContext,
    AIProposal,
    AIResult,
    AIStatus,
    AnalyzeRequest,
    Cell,
    Check,
    Environment,
    ExecuteRequest,
    Execution,
    ExecutionControllerResult,
    HealthData,
    Issue,
    Job,
    MoveCellOperation,
    Operation,
    ReanalyzeRequest,
    Repair,
    ReplaceCellOperation,
    ResourceRef,
    Verification,
    Version,
)
from app.services.storage_service import (
    StorageError,
    StorageService,
    compute_source_sha256,
)

PROMPT_VERSION = "v1"


class SandboxUnavailableError(Exception):
    """Raised when Docker sandbox is required but unavailable."""

    def __init__(self, message: str = "Sandbox environment is unavailable.") -> None:
        super().__init__(message)
        self.code = "SANDBOX_UNAVAILABLE"
        self.message = message


def _default_get_environment(profile: str) -> Environment:
    return execution_pkg.get_environment(profile)


def _default_execute_version(
    version: Version,
    files: list[ResourceRef],
    profile: str = "cpu-ml",
    execution_id: str | None = None,
) -> ExecutionControllerResult:
    return execution_pkg.execute_version(
        version, files, profile=profile, execution_id=execution_id
    )


def _default_verify(
    execution: Execution,
    baseline: Execution | None,
    issues: list[Issue],
    repairs: list[Repair],
    analysis_id: str | None = None,
) -> Verification:
    return verification_pkg.verify(
        execution, baseline, issues, repairs, analysis_id=analysis_id
    )


def _default_ai_analyze(context: AIContext) -> AIResult:
    return ai_engine.analyze(context)


def _default_ai_analyze_failure(context: AIContext) -> AIResult:
    return ai_engine.analyze_failure(context)


def _default_ai_summarize(report_facts: dict[str, Any]) -> str:
    return ai_engine.summarize(report_facts)


def _fallback_blocked_execution(
    execution_id: str,
    version_id: str,
    cells: list[Cell],
    reason: str,
    status: str = "blocked",
) -> ExecutionControllerResult:
    code_cells = [c for c in cells if c.cell_type == "code"]
    return ExecutionControllerResult(
        execution=Execution(
            execution_id=execution_id,
            version_id=version_id,
            status=status,  # type: ignore[arg-type]
            duration_ms=0,
            total_code_cells=len(code_cells),
            completed_code_cells=0,
            failed_cell_id=None,
            error=reason,
            cells=[],
            environment=None,
        ),
        executed_notebook_artifact_path=None,
        logs_artifact_path=None,
    )


def _fallback_verification(
    execution: Execution,
    baseline: Execution | None,
    issues: list[Issue],
    repairs: list[Repair],
) -> Verification:
    """Conservative fallback used only when Member 4's verifier is still a stub."""
    if execution.status == "passed":
        exec_repro = "passed"
        clean_status = "passed"
    elif execution.status in ("failed", "timeout"):
        exec_repro = "failed"
        clean_status = "failed"
    else:
        exec_repro = "not_tested"
        clean_status = "not_tested"

    checks: list[Check] = [
        Check(
            check_id=new_uuid(),
            issue_id=None,
            name="Clean execution",
            status=clean_status,  # type: ignore[arg-type]
            evidence=[
                f"Execution {execution.execution_id} finished with status '{execution.status}' "
                f"({execution.completed_code_cells}/{execution.total_code_cells} code cells)."
            ],
        )
    ]

    applied_issue_ids = {
        r.issue_id for r in repairs if r.applied_version_id == execution.version_id
    }
    for iss in issues:
        if iss.issue_id not in applied_issue_ids:
            continue
        if execution.status == "passed":
            chk_status = "passed"
            ev = [f"Repaired cell executed cleanly in execution {execution.execution_id}."]
        elif execution.status in ("failed", "timeout"):
            chk_status = "failed"
            ev = [f"Execution failed at cell '{execution.failed_cell_id}': {execution.error}"]
        else:
            chk_status = "not_tested"
            ev = [f"Execution status '{execution.status}' did not verify repair."]
        checks.append(
            Check(
                check_id=new_uuid(),
                issue_id=iss.issue_id,
                name=f"Issue resolution ({iss.category})",
                status=chk_status,  # type: ignore[arg-type]
                evidence=ev,
            )
        )

    return Verification(
        version_id=execution.version_id,
        execution_id=execution.execution_id,
        baseline_execution_id=baseline.execution_id if baseline else None,
        execution_reproducibility=exec_repro,  # type: ignore[arg-type]
        scientific_result_reproducibility="not_tested",
        checks=checks,
    )


class Orchestrator:
    """Coordinates static analysis, baseline/target sandbox runs, AI proposals, and verification."""

    def __init__(
        self,
        settings: Settings,
        repo: Repository,
        storage: StorageService,
        *,
        get_environment_fn: Callable[[str], Environment] = _default_get_environment,
        execute_version_fn: Callable[..., ExecutionControllerResult] = _default_execute_version,
        verify_fn: Callable[..., Verification] = _default_verify,
        ai_analyze_fn: Callable[[AIContext], AIResult] = _default_ai_analyze,
        ai_analyze_failure_fn: Callable[[AIContext], AIResult] = _default_ai_analyze_failure,
        ai_summarize_fn: Callable[[dict[str, Any]], str] = _default_ai_summarize,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.storage = storage
        self.get_environment_fn = get_environment_fn
        self.execute_version_fn = execute_version_fn
        self.verify_fn = verify_fn
        self.ai_analyze_fn = ai_analyze_fn
        self.ai_analyze_failure_fn = ai_analyze_failure_fn
        self.ai_summarize_fn = ai_summarize_fn

    def check_health(self) -> HealthData:
        sandbox_ok = False
        try:
            self.get_environment_fn("cpu-ml")
            sandbox_ok = True
        except Exception:
            sandbox_ok = False
        return HealthData(
            status="ok",
            sandbox_available=sandbox_ok,
            ai_configured=self.settings.ai_configured,
        )

    def enqueue_analyze(self, notebook_id: str, req: AnalyzeRequest) -> Job:
        self.repo.get_notebook(notebook_id)
        self.repo.get_version(req.version_id, notebook_id=notebook_id)
        return self.repo.create_job(
            notebook_id=notebook_id,
            version_id=req.version_id,
            kind="analyze",
            request=req.model_dump(),
        )

    def enqueue_execute(self, notebook_id: str, req: ExecuteRequest) -> Job:
        self.repo.get_notebook(notebook_id)
        self.repo.get_version(req.version_id, notebook_id=notebook_id)
        return self.repo.create_job(
            notebook_id=notebook_id,
            version_id=req.version_id,
            kind="execute",
            request=req.model_dump(),
        )

    def enqueue_reanalyze(self, notebook_id: str, req: ReanalyzeRequest) -> Job:
        self.repo.get_notebook(notebook_id)
        _, an_nb_id, _, repair_round = self.repo.get_analysis(
            req.analysis_id, notebook_id=notebook_id
        )
        if an_nb_id != notebook_id:
            raise NotFoundError("Analysis does not belong to this notebook.")
        if repair_round >= self.settings.max_ai_repair_rounds:
            raise ConflictError(
                "REPAIR_LIMIT",
                f"Maximum AI repair rounds ({self.settings.max_ai_repair_rounds}) reached.",
            )

        execution, ex_nb_id, _, _ = self.repo.get_execution_with_meta(req.execution_id)
        if ex_nb_id != notebook_id:
            raise NotFoundError("Execution does not belong to this notebook.")
        if execution.status not in ("failed", "timeout"):
            raise ConflictError(
                "NOT_READY",
                f"Reanalyze is only supported for failed or timed-out executions (got '{execution.status}').",
            )

        return self.repo.create_job(
            notebook_id=notebook_id,
            version_id=execution.version_id,
            kind="reanalyze",
            request=req.model_dump(),
        )

    def _safe_get_environment(self, warnings: list[str]) -> Environment | None:
        try:
            return self.get_environment_fn("cpu-ml")
        except NotImplementedError:
            warnings.append(
                "Sandbox environment inventory is not yet available; dependency checks were skipped."
            )
            return None
        except Exception as exc:
            warnings.append(
                f"Sandbox environment inspection unavailable ({exc}); dependency checks were skipped."
            )
            return None

    def _run_execution_and_persist(
        self,
        notebook_id: str,
        version: Version,
        cells: list[Cell],
        resource_refs: list[ResourceRef],
    ) -> Execution:
        execution_id = new_uuid()
        try:
            ctrl_res = self.execute_version_fn(
                version, resource_refs, profile="cpu-ml", execution_id=execution_id
            )
        except NotImplementedError:
            ctrl_res = _fallback_blocked_execution(
                execution_id,
                version.version_id,
                cells,
                "Sandbox execution subsystem is not implemented yet.",
                status="blocked",
            )
        except SandboxUnavailableError as exc:
            ctrl_res = _fallback_blocked_execution(
                execution_id,
                version.version_id,
                cells,
                exc.message,
                status="blocked",
            )
        except Exception as exc:
            ctrl_res = _fallback_blocked_execution(
                execution_id,
                version.version_id,
                cells,
                f"Sandbox infrastructure error: {exc}",
                status="error",
            )

        ex_dto = ctrl_res.execution
        # Ensure execution_id matches backend-allocated ID
        if ex_dto.execution_id != execution_id:
            ex_dto = ex_dto.model_copy(update={"execution_id": execution_id})

        out_key: str | None = None
        logs_key: str | None = None
        if ctrl_res.executed_notebook_artifact_path:
            target_key = self.storage.execution_notebook_key(notebook_id, execution_id)
            try:
                self.storage.copy_from_external_atomic(
                    target_key,
                    Path(ctrl_res.executed_notebook_artifact_path),
                    max_bytes=20 * 1024 * 1024,
                )
                out_key = target_key
            except (OSError, StorageError):
                out_key = None
        if ctrl_res.logs_artifact_path:
            target_logs = self.storage.execution_logs_key(notebook_id, execution_id)
            try:
                self.storage.copy_from_external_atomic(
                    target_logs,
                    Path(ctrl_res.logs_artifact_path),
                    max_bytes=5 * 1024 * 1024,
                )
                logs_key = target_logs
            except (OSError, StorageError):
                logs_key = None

        return self.repo.save_execution(
            ex_dto, output_storage_key=out_key, logs_storage_key=logs_key
        )

    def _merge_runtime_issue(
        self,
        analysis_id: str,
        version_id: str,
        cells: list[Cell],
        static_issues: list[Issue],
        execution: Execution,
    ) -> list[Issue]:
        """Confirm static issues or record a runtime failure issue when execution fails."""
        if execution.status not in ("failed", "timeout"):
            return static_issues

        cell_by_id = {c.cell_id: c for c in cells}
        failed_cid = execution.failed_cell_id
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
            category = "other"
            lower_err = err_text.lower()
            if "nameerror" in lower_err:
                category = "undefined_variable"
            elif "filenotfounderror" in lower_err:
                category = "missing_resource"
            elif "modulenotfounderror" in lower_err or "importerror" in lower_err:
                category = "missing_dependency"

            updated.append(
                Issue(
                    issue_id=new_uuid(),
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

    def _materialize_ai_proposals(
        self,
        analysis_id: str,
        version_id: str,
        cells: list[Cell],
        issues: list[Issue],
        proposals: list[AIProposal],
        warnings: list[str],
    ) -> tuple[list[Issue], list[Repair]]:
        cell_map = {c.cell_id: c for c in cells}
        issue_map = {i.issue_id: i for i in issues}
        repairs: list[Repair] = []

        for prop in proposals:
            target_issue_id: str
            if prop.existing_issue_id and prop.existing_issue_id in issue_map:
                target_issue_id = prop.existing_issue_id
                existing = issue_map[target_issue_id]
                if not existing.explanation and prop.explanation:
                    issue_map[target_issue_id] = existing.model_copy(
                        update={"explanation": prop.explanation}
                    )
            else:
                target_cell = cell_map.get(prop.cell_id) if prop.cell_id else None
                new_iss = Issue(
                    issue_id=new_uuid(),
                    analysis_id=analysis_id,
                    version_id=version_id,
                    category=prop.category,
                    cell_id=target_cell.cell_id if target_cell else None,
                    cell_index=target_cell.cell_index if target_cell else None,
                    severity=prop.severity,
                    status="potential",
                    source="ai",
                    message=prop.message,
                    evidence=list(prop.evidence),
                    explanation=prop.explanation,
                    repair_ids=[],
                )
                issue_map[new_iss.issue_id] = new_iss
                target_issue_id = new_iss.issue_id

            if not prop.operations:
                continue

            # Backend always verifies cell IDs and recomputes expected_source_sha256
            validated_ops: list[Operation] = []
            valid = True
            for op in prop.operations:
                target_cell = cell_map.get(op.cell_id)
                if target_cell is None:
                    valid = False
                    warnings.append(
                        f"Discarded AI repair proposal referencing unknown cell_id '{op.cell_id}'."
                    )
                    break
                actual_sha = compute_source_sha256(target_cell.source)
                if isinstance(op, ReplaceCellOperation):
                    validated_ops.append(
                        ReplaceCellOperation(
                            op="replace_cell",
                            cell_id=op.cell_id,
                            expected_source_sha256=actual_sha,
                            replacement_source=op.replacement_source,
                        )
                    )
                elif isinstance(op, MoveCellOperation):
                    if op.before_cell_id not in cell_map:
                        valid = False
                        warnings.append(
                            f"Discarded AI move proposal referencing unknown before_cell_id '{op.before_cell_id}'."
                        )
                        break
                    validated_ops.append(
                        MoveCellOperation(
                            op="move_cell",
                            cell_id=op.cell_id,
                            before_cell_id=op.before_cell_id,
                            expected_source_sha256=actual_sha,
                        )
                    )

            if not valid or not validated_ops:
                continue

            repair_id = new_uuid()
            repairs.append(
                Repair(
                    repair_id=repair_id,
                    issue_id=target_issue_id,
                    version_id=version_id,
                    operations=validated_ops,
                    explanation=prop.explanation,
                    assumptions=list(prop.assumptions),
                    decision="pending",
                    applied_version_id=None,
                )
            )
            iss = issue_map[target_issue_id]
            issue_map[target_issue_id] = iss.model_copy(
                update={"repair_ids": list(iss.repair_ids) + [repair_id]}
            )

        return list(issue_map.values()), repairs

    def run_analyze_job(
        self,
        job_id: str,
        notebook_id: str,
        version_id: str,
        request_dict: dict[str, Any],
    ) -> dict[str, Any]:
        version, _, cells = self.repo.get_version_details(version_id, notebook_id=notebook_id)
        file_infos, resource_refs = self.repo.get_notebook_resources(notebook_id)
        analysis_id = new_uuid()
        warnings: list[str] = []

        self.repo.update_job(job_id, "running", "static_analysis")
        env = self._safe_get_environment(warnings)
        issues = analyze_static(
            cells,
            file_infos,
            env,
            analysis_id=analysis_id,
            version_id=version_id,
        )

        baseline_exec: Execution | None = None
        if bool(request_dict.get("run_baseline", False)):
            self.repo.update_job(job_id, "running", "baseline_execution")
            baseline_exec = self._run_execution_and_persist(
                notebook_id, version, cells, resource_refs
            )
            issues = self._merge_runtime_issue(
                analysis_id, version_id, cells, issues, baseline_exec
            )

        allow_ai = bool(request_dict.get("allow_ai", False))
        self.repo.update_job(job_id, "running", "ai_analysis")
        ai_res = self._invoke_ai(
            allow_ai=allow_ai,
            is_failure_round=False,
            context=AIContext(
                notebook_id=notebook_id,
                version_id=version_id,
                cells=cells,
                static_findings=issues,
                available_files=file_infos,
                environment=env,
                execution=baseline_exec,
                prior_repairs=[],
                allow_ai=allow_ai,
            ),
            warnings=warnings,
        )

        self.repo.create_analysis(
            version_id=version_id,
            baseline_id=baseline_exec.execution_id if baseline_exec else None,
            parent_id=None,
            ai_status=ai_res.status,
            warnings=warnings,
            repair_round=0,
            analysis_id=analysis_id,
        )
        if ai_res.usage is not None:
            self.repo.save_ai_request(
                analysis_id=analysis_id,
                model=ai_res.usage.model,
                prompt_version=PROMPT_VERSION,
                status=ai_res.status,
                latency_ms=ai_res.usage.latency_ms,
                input_tokens=ai_res.usage.input_tokens,
                output_tokens=ai_res.usage.output_tokens,
                request_count=ai_res.usage.request_count,
                error_code=None if ai_res.status == "completed" else ai_res.status,
            )

        final_issues, repairs = self._materialize_ai_proposals(
            analysis_id, version_id, cells, issues, ai_res.proposals, warnings
        )
        self.repo.save_findings(analysis_id, final_issues, repairs)
        return {"analysis_id": analysis_id}

    def run_execute_job(
        self,
        job_id: str,
        notebook_id: str,
        version_id: str,
        request_dict: dict[str, Any],
    ) -> dict[str, Any]:
        version, _, cells = self.repo.get_version_details(version_id, notebook_id=notebook_id)
        _, resource_refs = self.repo.get_notebook_resources(notebook_id)

        self.repo.update_job(job_id, "running", "executing")
        execution = self._run_execution_and_persist(
            notebook_id, version, cells, resource_refs
        )

        self.repo.update_job(job_id, "running", "verifying")
        latest_analysis = self.repo.get_latest_analysis_for_notebook(notebook_id)
        if latest_analysis is not None:
            baseline = (
                self.repo.get_execution(latest_analysis.baseline_execution_id)
                if latest_analysis.baseline_execution_id
                else self.repo.get_baseline_execution_for_notebook(notebook_id)
            )
            issues = self.repo.get_issues(latest_analysis.analysis_id, notebook_id=notebook_id)
            repairs = self.repo.get_repairs(latest_analysis.analysis_id, notebook_id=notebook_id)
            verif = self.verify_execution(
                execution,
                baseline,
                issues,
                repairs,
                analysis_id=latest_analysis.analysis_id,
            )
            self.repo.save_verification(latest_analysis.analysis_id, verif)

        return {"execution_id": execution.execution_id}

    def run_reanalyze_job(
        self,
        job_id: str,
        notebook_id: str,
        version_id: str,
        request_dict: dict[str, Any],
    ) -> dict[str, Any]:
        parent_analysis_id = str(request_dict["analysis_id"])
        execution_id = str(request_dict["execution_id"])
        parent_analysis, _, _, parent_round = self.repo.get_analysis(
            parent_analysis_id, notebook_id=notebook_id
        )
        new_round = parent_round + 1
        if new_round > self.settings.max_ai_repair_rounds:
            raise ConflictError(
                "REPAIR_LIMIT",
                f"Maximum AI repair rounds ({self.settings.max_ai_repair_rounds}) exceeded.",
            )

        execution, _, _, _ = self.repo.get_execution_with_meta(execution_id)
        version, _, cells = self.repo.get_version_details(
            execution.version_id, notebook_id=notebook_id
        )
        file_infos, _ = self.repo.get_notebook_resources(notebook_id)
        prior_repairs = self.repo.get_repairs_for_version(version.version_id)
        if parent_analysis.version_id != version.version_id:
            prior_repairs = prior_repairs + self.repo.get_repairs(
                parent_analysis.analysis_id, notebook_id=notebook_id
            )

        new_analysis_id = new_uuid()
        warnings: list[str] = []

        self.repo.update_job(job_id, "running", "static_analysis")
        env = execution.environment or self._safe_get_environment(warnings)
        issues = analyze_static(
            cells,
            file_infos,
            env,
            analysis_id=new_analysis_id,
            version_id=version.version_id,
        )
        issues = self._merge_runtime_issue(
            new_analysis_id, version.version_id, cells, issues, execution
        )

        self.repo.update_job(job_id, "running", "ai_analysis")
        ai_res = self._invoke_ai(
            allow_ai=True,
            is_failure_round=True,
            context=AIContext(
                notebook_id=notebook_id,
                version_id=version.version_id,
                cells=cells,
                static_findings=issues,
                available_files=file_infos,
                environment=env,
                execution=execution,
                prior_repairs=prior_repairs,
                allow_ai=True,
            ),
            warnings=warnings,
        )

        baseline_id = parent_analysis.baseline_execution_id
        if baseline_id is None:
            base = self.repo.get_baseline_execution_for_notebook(notebook_id)
            baseline_id = base.execution_id if base else None

        self.repo.create_analysis(
            version_id=version.version_id,
            baseline_id=baseline_id,
            parent_id=parent_analysis.analysis_id,
            ai_status=ai_res.status,
            warnings=warnings,
            repair_round=new_round,
            analysis_id=new_analysis_id,
        )
        if ai_res.usage is not None:
            self.repo.save_ai_request(
                analysis_id=new_analysis_id,
                model=ai_res.usage.model,
                prompt_version=PROMPT_VERSION,
                status=ai_res.status,
                latency_ms=ai_res.usage.latency_ms,
                input_tokens=ai_res.usage.input_tokens,
                output_tokens=ai_res.usage.output_tokens,
                request_count=ai_res.usage.request_count,
                error_code=None if ai_res.status == "completed" else ai_res.status,
            )

        final_issues, repairs = self._materialize_ai_proposals(
            new_analysis_id, version.version_id, cells, issues, ai_res.proposals, warnings
        )
        self.repo.save_findings(new_analysis_id, final_issues, repairs)
        return {"analysis_id": new_analysis_id}

    def _invoke_ai(
        self,
        *,
        allow_ai: bool,
        is_failure_round: bool,
        context: AIContext,
        warnings: list[str],
    ) -> AIResult:
        if not allow_ai:
            return AIResult(
                status="skipped",
                summary=None,
                proposals=[],
                warnings=[],
                usage=None,
            )
        try:
            fn = self.ai_analyze_failure_fn if is_failure_round else self.ai_analyze_fn
            res = fn(context)
            warnings.extend(res.warnings)
            return res
        except NotImplementedError:
            warnings.append("AI engine module is not yet implemented; static findings preserved.")
            return AIResult(
                status="unavailable",
                summary=None,
                proposals=[],
                warnings=[],
                usage=None,
            )
        except Exception as exc:
            warnings.append(f"AI analysis unavailable ({exc}); static findings preserved.")
            return AIResult(
                status="unavailable",
                summary=None,
                proposals=[],
                warnings=[],
                usage=None,
            )

    def verify_execution(
        self,
        execution: Execution,
        baseline: Execution | None,
        issues: list[Issue],
        repairs: list[Repair],
        analysis_id: str | None = None,
    ) -> Verification:
        try:
            return self.verify_fn(
                execution, baseline, issues, repairs, analysis_id=analysis_id
            )
        except NotImplementedError:
            return _fallback_verification(execution, baseline, issues, repairs)

    def optional_summarize(
        self, allow_ai: bool, ai_status: AIStatus, report_facts: dict[str, Any]
    ) -> str | None:
        if not allow_ai or ai_status != "completed":
            return None
        try:
            text = self.ai_summarize_fn(report_facts)
            return text.strip() if text and text.strip() else None
        except Exception:
            return None

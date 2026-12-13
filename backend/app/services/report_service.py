"""Report assembly and downloadable artifact packaging service (Owner: Member 2)."""

from __future__ import annotations

from app.database.repository import ConflictError, NotFoundError, Repository
from app.engines.report_builder import (
    build_report,
    build_report_package_zip,
    render_report_html,
)
from app.schemas.dtos import Report, Verification
from app.services.orchestrator import Orchestrator
from app.services.storage_service import StorageService


class ReportService:
    def __init__(
        self,
        repo: Repository,
        storage: StorageService,
        orchestrator: Orchestrator,
    ) -> None:
        self.repo = repo
        self.storage = storage
        self.orchestrator = orchestrator

    def _validate_pair(
        self, notebook_id: str, execution_id: str, analysis_id: str
    ) -> tuple:
        nb = self.repo.get_notebook(notebook_id)
        analysis, an_nb_id, _, _ = self.repo.get_analysis(
            analysis_id, notebook_id=notebook_id
        )
        execution, ex_nb_id, _, logs_key = self.repo.get_execution_with_meta(execution_id)
        if an_nb_id != notebook_id or ex_nb_id != notebook_id:
            raise NotFoundError(
                "Analysis and execution must belong to the requested notebook."
            )
        if execution.status in ("queued", "running"):
            raise ConflictError(
                "NOT_READY",
                f"Execution '{execution_id}' is not finished yet (status='{execution.status}').",
            )
        return nb, analysis, execution, logs_key

    def get_verification(
        self, notebook_id: str, execution_id: str, analysis_id: str
    ) -> Verification:
        _, analysis, execution, _ = self._validate_pair(
            notebook_id, execution_id, analysis_id
        )
        existing = self.repo.get_verification(notebook_id, execution_id, analysis_id)
        if existing is not None:
            return existing

        baseline = None
        if analysis.baseline_execution_id:
            baseline = self.repo.get_execution(analysis.baseline_execution_id)
        else:
            candidate = self.repo.get_baseline_execution_for_notebook(notebook_id)
            if candidate is not None and candidate.execution_id != execution.execution_id:
                baseline = candidate

        issues = self.repo.get_issues(analysis_id, notebook_id=notebook_id)
        repairs = self.repo.get_repairs(analysis_id, notebook_id=notebook_id)
        verif = self.orchestrator.verify_execution(
            execution, baseline, issues, repairs, analysis_id=analysis_id
        )
        return self.repo.save_verification(analysis_id, verif)

    def get_report(
        self, notebook_id: str, execution_id: str, analysis_id: str
    ) -> Report:
        nb, analysis, execution, logs_key = self._validate_pair(
            notebook_id, execution_id, analysis_id
        )
        cached = self.repo.get_report(notebook_id, execution_id, analysis_id)
        if cached is not None:
            return cached[0]

        verif = self.get_verification(notebook_id, execution_id, analysis_id)
        baseline = None
        if verif.baseline_execution_id:
            baseline = self.repo.get_execution(verif.baseline_execution_id)

        issues = self.repo.get_issues(analysis_id, notebook_id=notebook_id)
        repairs = self.repo.get_repairs(analysis_id, notebook_id=notebook_id)

        # AI summarize is strictly optional and only runs when AI completed earlier
        summary_override = self.orchestrator.optional_summarize(
            allow_ai=(analysis.ai_status == "completed"),
            ai_status=analysis.ai_status,
            report_facts={
                "notebook_id": notebook_id,
                "version_id": execution.version_id,
                "execution_status": execution.status,
                "execution_reproducibility": verif.execution_reproducibility,
                "scientific_result_reproducibility": verif.scientific_result_reproducibility,
                "issues_count": len(issues),
            },
        )

        report = build_report(
            nb,
            analysis,
            execution,
            verif,
            baseline=baseline,
            issues=issues,
            repairs=repairs,
            summary=summary_override,
        )

        html_str = render_report_html(report)
        html_key = self.storage.report_html_key(notebook_id, analysis_id, execution_id)
        self.storage.write_bytes_atomic(html_key, html_str.encode("utf-8"), overwrite=True)

        _, ver_key, _ = self.repo.get_version_details(
            execution.version_id, notebook_id=notebook_id
        )
        ver_bytes = self.storage.read_bytes(ver_key)
        logs_bytes = None
        if logs_key:
            try:
                logs_bytes = self.storage.read_bytes(logs_key)
            except FileNotFoundError:
                logs_bytes = None

        zip_bytes = build_report_package_zip(
            notebook_filename=nb.filename,
            version_notebook_bytes=ver_bytes,
            report=report,
            report_html=html_str,
            logs_bytes=logs_bytes,
        )
        pkg_key = self.storage.report_package_key(notebook_id, analysis_id, execution_id)
        self.storage.write_bytes_atomic(pkg_key, zip_bytes, overwrite=True)

        self.repo.save_report(
            report,
            {
                "html_storage_key": html_key,
                "package_storage_key": pkg_key,
            },
        )
        return report

    def get_download_artifact(
        self,
        notebook_id: str,
        artifact: str,
        *,
        version_id: str | None = None,
        execution_id: str | None = None,
        analysis_id: str | None = None,
    ) -> tuple[bytes, str, str]:
        nb = self.repo.get_notebook(notebook_id)
        if artifact == "notebook":
            if not version_id:
                raise ConflictError("INVALID_REQUEST", "version_id is required for notebook download.")
            _, ver_key, _ = self.repo.get_version_details(version_id, notebook_id=notebook_id)
            return (
                self.storage.read_bytes(ver_key),
                "application/x-ipynb+json",
                nb.filename,
            )

        if artifact in ("report", "package"):
            if not execution_id or not analysis_id:
                raise ConflictError(
                    "INVALID_REQUEST",
                    f"execution_id and analysis_id are required for {artifact} download.",
                )
            self.get_report(notebook_id, execution_id, analysis_id)
            cached = self.repo.get_report(notebook_id, execution_id, analysis_id)
            assert cached is not None
            _, keys = cached
            if artifact == "report":
                return (
                    self.storage.read_bytes(keys["html_storage_key"]),  # type: ignore[arg-type]
                    "text/html; charset=utf-8",
                    f"{notebook_id}_report.html",
                )
            pkg_key = keys.get("package_storage_key")
            if not pkg_key:
                raise NotFoundError("Report package artifact not found.")
            return (
                self.storage.read_bytes(pkg_key),
                "application/zip",
                f"{notebook_id}_package.zip",
            )

        raise ConflictError("INVALID_REQUEST", f"Unsupported artifact type '{artifact}'.")

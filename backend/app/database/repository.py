"""Typed repository returning shared Pydantic DTOs (Owner: Member 2)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.database.db import Database
from app.database.models import (
    AIRequestORM,
    AnalysisORM,
    CellExecutionResultORM,
    EnvironmentSnapshotORM,
    ExecutionORM,
    IssueORM,
    JobORM,
    NotebookORM,
    NotebookVersionORM,
    RepairORM,
    ReportORM,
    UploadedFileORM,
    VerificationResultORM,
    utc_now_iso,
)
from app.schemas.dtos import (
    AIStatus,
    Analysis,
    Cell,
    CellResult,
    Check,
    Environment,
    Execution,
    FileInfo,
    Issue,
    Job,
    JobError,
    JobResult,
    Notebook,
    Operation,
    Repair,
    RepairDecision,
    Report,
    ResourceRef,
    Verification,
    Version,
)


class RepositoryError(Exception):
    """Base error raised by repository operations."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class NotFoundError(RepositoryError):
    def __init__(self, message: str = "Resource not found.") -> None:
        super().__init__("NOT_FOUND", message)


class ConflictError(RepositoryError):
    pass


def new_uuid() -> str:
    return str(uuid.uuid4())


def _orm_to_file_info(row: UploadedFileORM) -> FileInfo:
    return FileInfo(
        file_id=row.id,
        relative_path=row.relative_path,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
    )


def _orm_to_version(row: NotebookVersionORM) -> Version:
    return Version(
        version_id=row.id,
        notebook_id=row.notebook_id,
        parent_version_id=row.parent_version_id,
        sha256=row.sha256,
        created_at=row.created_at,
    )


def _orm_to_notebook(row: NotebookORM, files: list[UploadedFileORM]) -> Notebook:
    if row.original_version_id is None or row.current_version_id is None:
        raise RepositoryError("INTERNAL_ERROR", f"Notebook {row.id} has incomplete version pointers.")
    return Notebook(
        notebook_id=row.id,
        filename=row.filename,
        original_version_id=row.original_version_id,
        current_version_id=row.current_version_id,
        total_cells=row.total_cells,
        code_cells=row.code_cells,
        markdown_cells=row.markdown_cells,
        created_at=row.created_at,
        files=[_orm_to_file_info(f) for f in files],
    )


def _orm_to_analysis(row: AnalysisORM) -> Analysis:
    return Analysis(
        analysis_id=row.id,
        version_id=row.version_id,
        baseline_execution_id=row.baseline_execution_id,
        ai_status=row.ai_status,  # type: ignore[arg-type]
        warnings=list(row.warnings_json or []),
    )


def _orm_to_issue(row: IssueORM, repair_ids: list[str]) -> Issue:
    return Issue(
        issue_id=row.id,
        analysis_id=row.analysis_id,
        version_id=row.version_id,
        category=row.category,  # type: ignore[arg-type]
        cell_id=row.cell_id,
        cell_index=row.cell_index,
        severity=row.severity,  # type: ignore[arg-type]
        status=row.status,  # type: ignore[arg-type]
        source=row.source,  # type: ignore[arg-type]
        message=row.message,
        evidence=list(row.evidence_json or []),
        explanation=row.explanation,
        repair_ids=repair_ids,
    )


def _deserialize_operations(raw_ops: list[dict[str, Any]]) -> list[Operation]:
    from pydantic import TypeAdapter

    adapter = TypeAdapter(list[Operation])
    return adapter.validate_python(raw_ops)


def _orm_to_repair(row: RepairORM) -> Repair:
    return Repair(
        repair_id=row.id,
        issue_id=row.issue_id,
        version_id=row.version_id,
        operations=_deserialize_operations(list(row.operations_json or [])),
        explanation=row.explanation,
        assumptions=list(row.assumptions_json or []),
        decision=row.decision,  # type: ignore[arg-type]
        applied_version_id=row.applied_version_id,
    )


def _orm_to_environment(row: EnvironmentSnapshotORM | None) -> Environment | None:
    if row is None:
        return None
    return Environment(
        image_id=row.image_id,
        python_version=row.python_version,
        platform=row.platform,
        packages=dict(row.packages_json or {}),
        network_enabled=bool(row.network_enabled),
        resource_hashes=dict(row.resource_hashes_json or {}),
    )


def _orm_to_execution(
    row: ExecutionORM,
    cells: list[CellExecutionResultORM],
    env: EnvironmentSnapshotORM | None,
) -> Execution:
    return Execution(
        execution_id=row.id,
        version_id=row.version_id,
        status=row.status,  # type: ignore[arg-type]
        duration_ms=row.duration_ms,
        total_code_cells=row.total_code_cells,
        completed_code_cells=row.completed_code_cells,
        failed_cell_id=row.failed_cell_id,
        error=row.error,
        cells=[
            CellResult(
                cell_id=c.cell_id,
                status=c.status,  # type: ignore[arg-type]
                duration_ms=c.duration_ms,
                error=c.error,
                output_excerpt=c.output_excerpt,
            )
            for c in cells
        ],
        environment=_orm_to_environment(env),
    )


def _orm_to_job(row: JobORM) -> Job:
    result = JobResult.model_validate(row.result_json) if row.result_json is not None else None
    error = JobError.model_validate(row.error_json) if row.error_json is not None else None
    return Job(
        job_id=row.id,
        status=row.status,  # type: ignore[arg-type]
        stage=row.stage,
        result=result,
        error=error,
    )


class Repository:
    """Typed persistence boundary returning shared Pydantic DTOs only."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Notebooks, Versions, Cells, Files
    # ------------------------------------------------------------------

    def create_notebook(
        self,
        metadata: dict[str, Any],
        original_version: dict[str, Any],
        files: list[dict[str, Any]],
    ) -> Notebook:
        notebook_id = metadata.get("notebook_id") or new_uuid()
        version_id = original_version.get("version_id") or new_uuid()
        now = metadata.get("created_at") or utc_now_iso()

        with self.db.session() as sess:
            nb = NotebookORM(
                id=notebook_id,
                filename=metadata["filename"],
                original_version_id=None,
                current_version_id=None,
                total_cells=metadata["total_cells"],
                code_cells=metadata["code_cells"],
                markdown_cells=metadata["markdown_cells"],
                created_at=now,
            )
            sess.add(nb)
            sess.flush()

            ver = NotebookVersionORM(
                id=version_id,
                notebook_id=notebook_id,
                parent_version_id=None,
                storage_key=original_version["storage_key"],
                sha256=original_version["sha256"],
                cells_json=[
                    c.model_dump() if isinstance(c, Cell) else dict(c)
                    for c in original_version["cells"]
                ],
                created_at=original_version.get("created_at") or now,
            )
            sess.add(ver)
            sess.flush()

            file_rows: list[UploadedFileORM] = []
            for f in files:
                fr = UploadedFileORM(
                    id=f.get("file_id") or new_uuid(),
                    notebook_id=notebook_id,
                    relative_path=f["relative_path"],
                    storage_key=f["storage_key"],
                    size_bytes=f["size_bytes"],
                    sha256=f["sha256"],
                    created_at=now,
                )
                sess.add(fr)
                file_rows.append(fr)
            sess.flush()

            nb.original_version_id = version_id
            nb.current_version_id = version_id
            sess.flush()

            return _orm_to_notebook(nb, file_rows)

    def _get_notebook_orm(self, sess: Session, notebook_id: str) -> NotebookORM:
        row = sess.get(NotebookORM, notebook_id)
        if row is None:
            raise NotFoundError(f"Notebook '{notebook_id}' not found.")
        return row

    def get_notebook(self, notebook_id: str) -> Notebook:
        with self.db.session() as sess:
            nb = self._get_notebook_orm(sess, notebook_id)
            files = list(
                sess.scalars(
                    select(UploadedFileORM)
                    .where(UploadedFileORM.notebook_id == notebook_id)
                    .order_by(UploadedFileORM.relative_path)
                )
            )
            return _orm_to_notebook(nb, files)

    def list_notebooks(self) -> list[Notebook]:
        with self.db.session() as sess:
            nbs = list(
                sess.scalars(
                    select(NotebookORM).order_by(NotebookORM.created_at.desc())
                )
            )
            if not nbs:
                return []
            nb_ids = [n.id for n in nbs]
            all_files = list(
                sess.scalars(
                    select(UploadedFileORM)
                    .where(UploadedFileORM.notebook_id.in_(nb_ids))
                    .order_by(UploadedFileORM.relative_path)
                )
            )
            files_by_nb: dict[str, list[UploadedFileORM]] = {n.id: [] for n in nbs}
            for f in all_files:
                files_by_nb[f.notebook_id].append(f)
            return [_orm_to_notebook(n, files_by_nb[n.id]) for n in nbs]

    def get_version(self, version_id: str, notebook_id: str | None = None) -> Version:
        with self.db.session() as sess:
            ver = sess.get(NotebookVersionORM, version_id)
            if ver is None:
                raise NotFoundError(f"Version '{version_id}' not found.")
            if notebook_id is not None and ver.notebook_id != notebook_id:
                raise NotFoundError(
                    f"Version '{version_id}' does not belong to notebook '{notebook_id}'."
                )
            return _orm_to_version(ver)

    def get_version_details(
        self, version_id: str, notebook_id: str | None = None
    ) -> tuple[Version, str, list[Cell]]:
        with self.db.session() as sess:
            ver = sess.get(NotebookVersionORM, version_id)
            if ver is None:
                raise NotFoundError(f"Version '{version_id}' not found.")
            if notebook_id is not None and ver.notebook_id != notebook_id:
                raise NotFoundError(
                    f"Version '{version_id}' does not belong to notebook '{notebook_id}'."
                )
            cells = [Cell.model_validate(c) for c in ver.cells_json]
            return _orm_to_version(ver), ver.storage_key, cells

    def get_cells(self, version_id: str, notebook_id: str | None = None) -> list[Cell]:
        _, _, cells = self.get_version_details(version_id, notebook_id=notebook_id)
        return cells

    def get_notebook_resources(self, notebook_id: str) -> tuple[list[FileInfo], list[ResourceRef]]:
        with self.db.session() as sess:
            self._get_notebook_orm(sess, notebook_id)
            files = list(
                sess.scalars(
                    select(UploadedFileORM)
                    .where(UploadedFileORM.notebook_id == notebook_id)
                    .order_by(UploadedFileORM.relative_path)
                )
            )
            infos = [_orm_to_file_info(f) for f in files]
            refs = [
                ResourceRef(
                    file_id=f.id,
                    relative_path=f.relative_path,
                    storage_key=f.storage_key,
                    sha256=f.sha256,
                )
                for f in files
            ]
            return infos, refs

    # ------------------------------------------------------------------
    # Analyses, Issues, Repairs
    # ------------------------------------------------------------------

    def create_analysis(
        self,
        version_id: str,
        baseline_id: str | None,
        parent_id: str | None,
        ai_status: AIStatus,
        warnings: list[str],
        repair_round: int = 0,
        analysis_id: str | None = None,
    ) -> Analysis:
        aid = analysis_id or new_uuid()
        now = utc_now_iso()
        with self.db.session() as sess:
            ver = sess.get(NotebookVersionORM, version_id)
            if ver is None:
                raise NotFoundError(f"Version '{version_id}' not found.")
            if baseline_id is not None:
                ex = sess.get(ExecutionORM, baseline_id)
                if ex is None:
                    raise NotFoundError(f"Baseline execution '{baseline_id}' not found.")
            if parent_id is not None:
                parent = sess.get(AnalysisORM, parent_id)
                if parent is None:
                    raise NotFoundError(f"Parent analysis '{parent_id}' not found.")
                parent_ver = sess.get(NotebookVersionORM, parent.version_id)
                if parent_ver is None or parent_ver.notebook_id != ver.notebook_id:
                    raise ConflictError(
                        "INVALID_REQUEST",
                        "Parent analysis belongs to a different notebook.",
                    )

            row = AnalysisORM(
                id=aid,
                version_id=version_id,
                baseline_execution_id=baseline_id,
                parent_analysis_id=parent_id,
                ai_status=ai_status,
                warnings_json=list(warnings),
                repair_round=repair_round,
                created_at=now,
            )
            sess.add(row)
            sess.flush()
            return _orm_to_analysis(row)

    def get_analysis(
        self, analysis_id: str, notebook_id: str | None = None
    ) -> tuple[Analysis, str, str | None, int]:
        """Return (Analysis, notebook_id, parent_analysis_id, repair_round)."""
        with self.db.session() as sess:
            row = sess.get(AnalysisORM, analysis_id)
            if row is None:
                raise NotFoundError(f"Analysis '{analysis_id}' not found.")
            ver = sess.get(NotebookVersionORM, row.version_id)
            if ver is None:
                raise NotFoundError(f"Version '{row.version_id}' not found.")
            if notebook_id is not None and ver.notebook_id != notebook_id:
                raise NotFoundError(
                    f"Analysis '{analysis_id}' does not belong to notebook '{notebook_id}'."
                )
            return (
                _orm_to_analysis(row),
                ver.notebook_id,
                row.parent_analysis_id,
                row.repair_round,
            )

    def save_findings(
        self, analysis_id: str, issues: list[Issue], repairs: list[Repair]
    ) -> None:
        now = utc_now_iso()
        with self.db.session() as sess:
            analysis = sess.get(AnalysisORM, analysis_id)
            if analysis is None:
                raise NotFoundError(f"Analysis '{analysis_id}' not found.")

            issue_ids = {iss.issue_id for iss in issues}
            for iss in issues:
                if iss.analysis_id != analysis_id or iss.version_id != analysis.version_id:
                    raise ConflictError(
                        "INVALID_REQUEST",
                        "Issue analysis_id/version_id mismatch.",
                    )
                sess.add(
                    IssueORM(
                        id=iss.issue_id,
                        analysis_id=iss.analysis_id,
                        version_id=iss.version_id,
                        category=iss.category,
                        cell_id=iss.cell_id,
                        cell_index=iss.cell_index,
                        severity=iss.severity,
                        status=iss.status,
                        source=iss.source,
                        message=iss.message,
                        evidence_json=list(iss.evidence),
                        explanation=iss.explanation,
                        created_at=now,
                    )
                )
            sess.flush()

            for rep in repairs:
                if rep.version_id != analysis.version_id:
                    raise ConflictError(
                        "INVALID_REQUEST",
                        "Repair version_id does not match analysis version_id.",
                    )
                if rep.issue_id not in issue_ids:
                    # Also allow linking to an issue already persisted in same analysis
                    existing = sess.get(IssueORM, rep.issue_id)
                    if existing is None or existing.analysis_id != analysis_id:
                        raise ConflictError(
                            "INVALID_REQUEST",
                            f"Repair references unknown issue '{rep.issue_id}'.",
                        )
                ops_dicts = [op.model_dump() for op in rep.operations]
                sess.add(
                    RepairORM(
                        id=rep.repair_id,
                        issue_id=rep.issue_id,
                        version_id=rep.version_id,
                        original_operations_json=ops_dicts,
                        operations_json=ops_dicts,
                        explanation=rep.explanation,
                        assumptions_json=list(rep.assumptions),
                        decision=rep.decision,
                        reviewed_at=None,
                        applied_version_id=rep.applied_version_id,
                        created_at=now,
                    )
                )

    def get_issues(self, analysis_id: str, notebook_id: str | None = None) -> list[Issue]:
        with self.db.session() as sess:
            analysis = sess.get(AnalysisORM, analysis_id)
            if analysis is None:
                raise NotFoundError(f"Analysis '{analysis_id}' not found.")
            if notebook_id is not None:
                ver = sess.get(NotebookVersionORM, analysis.version_id)
                if ver is None or ver.notebook_id != notebook_id:
                    raise NotFoundError(
                        f"Analysis '{analysis_id}' does not belong to notebook '{notebook_id}'."
                    )

            issue_rows = list(
                sess.scalars(
                    select(IssueORM)
                    .where(IssueORM.analysis_id == analysis_id)
                    .order_by(IssueORM.created_at, IssueORM.id)
                )
            )
            if not issue_rows:
                return []

            issue_ids = [i.id for i in issue_rows]
            repair_rows = list(
                sess.scalars(
                    select(RepairORM)
                    .where(RepairORM.issue_id.in_(issue_ids))
                    .order_by(RepairORM.created_at, RepairORM.id)
                )
            )
            repairs_by_issue: dict[str, list[str]] = {iid: [] for iid in issue_ids}
            for r in repair_rows:
                repairs_by_issue[r.issue_id].append(r.id)

            return [_orm_to_issue(i, repairs_by_issue[i.id]) for i in issue_rows]

    def get_repairs(self, analysis_id: str, notebook_id: str | None = None) -> list[Repair]:
        with self.db.session() as sess:
            analysis = sess.get(AnalysisORM, analysis_id)
            if analysis is None:
                raise NotFoundError(f"Analysis '{analysis_id}' not found.")
            if notebook_id is not None:
                ver = sess.get(NotebookVersionORM, analysis.version_id)
                if ver is None or ver.notebook_id != notebook_id:
                    raise NotFoundError(
                        f"Analysis '{analysis_id}' does not belong to notebook '{notebook_id}'."
                    )

            stmt = (
                select(RepairORM)
                .join(IssueORM, RepairORM.issue_id == IssueORM.id)
                .where(IssueORM.analysis_id == analysis_id)
                .order_by(RepairORM.created_at, RepairORM.id)
            )
            rows = list(sess.scalars(stmt))
            return [_orm_to_repair(r) for r in rows]

    def get_repairs_for_version(self, version_id: str) -> list[Repair]:
        with self.db.session() as sess:
            rows = list(
                sess.scalars(
                    select(RepairORM)
                    .where(RepairORM.version_id == version_id)
                    .order_by(RepairORM.created_at, RepairORM.id)
                )
            )
            return [_orm_to_repair(r) for r in rows]

    def get_repair(self, repair_id: str) -> Repair:
        with self.db.session() as sess:
            row = sess.get(RepairORM, repair_id)
            if row is None:
                raise NotFoundError(f"Repair '{repair_id}' not found.")
            return _orm_to_repair(row)

    def review_repair(
        self,
        repair_id: str,
        decision: RepairDecision,
        operations: list[Operation] | None = None,
    ) -> Repair:
        with self.db.session() as sess:
            row = sess.get(RepairORM, repair_id)
            if row is None:
                raise NotFoundError(f"Repair '{repair_id}' not found.")
            if row.applied_version_id is not None:
                raise ConflictError(
                    "REPAIR_CONFLICT",
                    f"Repair '{repair_id}' has already been applied to version '{row.applied_version_id}'.",
                )
            ver = sess.get(NotebookVersionORM, row.version_id)
            nb = sess.get(NotebookORM, ver.notebook_id) if ver is not None else None
            if nb is not None and nb.current_version_id != row.version_id:
                raise ConflictError(
                    "STALE_VERSION",
                    "Repair targets an older version that is no longer the current notebook version.",
                )

            if decision == "edited":
                if not operations:
                    raise ConflictError(
                        "INVALID_REQUEST",
                        "Edited decision requires a non-empty operations list.",
                    )
                row.operations_json = [op.model_dump() for op in operations]
            elif operations is not None:
                raise ConflictError(
                    "INVALID_REQUEST",
                    f"Decision '{decision}' must omit operations.",
                )

            row.decision = decision
            row.reviewed_at = utc_now_iso()
            sess.flush()
            return _orm_to_repair(row)

    def get_repairs_by_ids(self, repair_ids: list[str]) -> list[Repair]:
        with self.db.session() as sess:
            rows = list(
                sess.scalars(select(RepairORM).where(RepairORM.id.in_(repair_ids)))
            )
            by_id = {r.id: _orm_to_repair(r) for r in rows}
            missing = [rid for rid in repair_ids if rid not in by_id]
            if missing:
                raise NotFoundError(f"Repair(s) not found: {', '.join(missing)}")
            return [by_id[rid] for rid in repair_ids]

    def commit_repaired_version(
        self,
        parent_id: str,
        version: dict[str, Any],
        repair_ids: list[str],
        notebook_id: str | None = None,
    ) -> Version:
        now = version.get("created_at") or utc_now_iso()
        new_version_id = version.get("version_id") or new_uuid()
        with self.db.session() as sess:
            parent = sess.get(NotebookVersionORM, parent_id)
            if parent is None:
                raise NotFoundError(f"Version '{parent_id}' not found.")
            if notebook_id is not None and parent.notebook_id != notebook_id:
                raise NotFoundError(
                    f"Version '{parent_id}' does not belong to notebook '{notebook_id}'."
                )

            nb = sess.get(NotebookORM, parent.notebook_id)
            if nb is None:
                raise NotFoundError(f"Notebook '{parent.notebook_id}' not found.")
            if nb.current_version_id != parent_id:
                raise ConflictError(
                    "STALE_VERSION",
                    f"Version '{parent_id}' is stale; current version is '{nb.current_version_id}'.",
                )

            repairs = list(
                sess.scalars(select(RepairORM).where(RepairORM.id.in_(repair_ids)))
            )
            if len(repairs) != len(set(repair_ids)):
                raise NotFoundError("One or more repair IDs were not found.")

            for rep in repairs:
                if rep.version_id != parent_id:
                    raise ConflictError(
                        "REPAIR_CONFLICT",
                        f"Repair '{rep.id}' targets version '{rep.version_id}', not '{parent_id}'.",
                    )
                if rep.applied_version_id is not None:
                    raise ConflictError(
                        "REPAIR_CONFLICT",
                        f"Repair '{rep.id}' was already applied.",
                    )
                if rep.decision not in ("accepted", "edited"):
                    raise ConflictError(
                        "REPAIR_CONFLICT",
                        f"Repair '{rep.id}' is not approved (decision='{rep.decision}').",
                    )

            new_ver = NotebookVersionORM(
                id=new_version_id,
                notebook_id=nb.id,
                parent_version_id=parent_id,
                storage_key=version["storage_key"],
                sha256=version["sha256"],
                cells_json=[
                    c.model_dump() if isinstance(c, Cell) else dict(c)
                    for c in version["cells"]
                ],
                created_at=now,
            )
            sess.add(new_ver)
            sess.flush()

            nb.current_version_id = new_version_id
            for rep in repairs:
                rep.applied_version_id = new_version_id

            sess.flush()
            return _orm_to_version(new_ver)

    # ------------------------------------------------------------------
    # Jobs
    # ------------------------------------------------------------------

    def create_job(
        self,
        notebook_id: str,
        version_id: str,
        kind: str,
        request: dict[str, Any],
    ) -> Job:
        now = utc_now_iso()
        job_id = new_uuid()
        with self.db.session() as sess:
            nb = self._get_notebook_orm(sess, notebook_id)
            ver = sess.get(NotebookVersionORM, version_id)
            if ver is None or ver.notebook_id != nb.id:
                raise NotFoundError(
                    f"Version '{version_id}' not found for notebook '{notebook_id}'."
                )

            active = sess.scalar(
                select(JobORM.id).where(
                    JobORM.notebook_id == notebook_id,
                    JobORM.status.in_(["queued", "running"]),
                )
            )
            if active is not None:
                raise ConflictError(
                    "JOB_ACTIVE",
                    f"An active job ('{active}') is already queued or running for this notebook.",
                )

            row = JobORM(
                id=job_id,
                notebook_id=notebook_id,
                version_id=version_id,
                kind=kind,
                status="queued",
                stage="queued",
                request_json=dict(request),
                result_json=None,
                error_json=None,
                created_at=now,
                updated_at=now,
                started_at=None,
                finished_at=None,
            )
            sess.add(row)
            sess.flush()
            return _orm_to_job(row)

    def get_job(self, job_id: str) -> Job:
        with self.db.session() as sess:
            row = sess.get(JobORM, job_id)
            if row is None:
                raise NotFoundError(f"Job '{job_id}' not found.")
            return _orm_to_job(row)

    def claim_next_job(self) -> tuple[Job, str, str, str, dict[str, Any]] | None:
        """Atomically claim the next queued job if no job is currently running.

        Returns ``(Job, notebook_id, version_id, kind, request_json)`` or ``None``.
        """
        now = utc_now_iso()
        with self.db.session() as sess:
            running_count = sess.scalar(
                select(func.count()).select_from(JobORM).where(JobORM.status == "running")
            )
            if running_count and running_count > 0:
                return None

            candidate = sess.scalar(
                select(JobORM)
                .where(JobORM.status == "queued")
                .order_by(JobORM.created_at.asc(), JobORM.id.asc())
                .limit(1)
            )
            if candidate is None:
                return None

            initial_stage = "parsing" if candidate.kind in ("analyze", "reanalyze") else "executing"
            res = sess.execute(
                update(JobORM)
                .where(JobORM.id == candidate.id, JobORM.status == "queued")
                .values(
                    status="running",
                    stage=initial_stage,
                    started_at=now,
                    updated_at=now,
                )
            )
            if res.rowcount != 1:
                return None

            sess.expire(candidate)
            claimed = sess.get(JobORM, candidate.id)
            assert claimed is not None
            return (
                _orm_to_job(claimed),
                claimed.notebook_id,
                claimed.version_id,
                claimed.kind,
                dict(claimed.request_json or {}),
            )

    def update_job(
        self,
        job_id: str,
        status: str,
        stage: str,
        result: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
    ) -> Job:
        now = utc_now_iso()
        with self.db.session() as sess:
            row = sess.get(JobORM, job_id)
            if row is None:
                raise NotFoundError(f"Job '{job_id}' not found.")
            row.status = status
            row.stage = stage
            row.updated_at = now
            if result is not None:
                row.result_json = result
            if error is not None:
                row.error_json = error
            if status in ("completed", "failed"):
                row.finished_at = now
            sess.flush()
            return _orm_to_job(row)

    def recover_stale_jobs(self) -> int:
        """Mark any jobs left in 'running' state after a worker crash/restart as failed."""
        now = utc_now_iso()
        with self.db.session() as sess:
            res = sess.execute(
                update(JobORM)
                .where(JobORM.status == "running")
                .values(
                    status="failed",
                    error_json={
                        "code": "WORKER_RESTARTED",
                        "message": "Job was interrupted by worker restart.",
                    },
                    updated_at=now,
                    finished_at=now,
                )
            )
            return int(res.rowcount or 0)

    # ------------------------------------------------------------------
    # Executions, Verifications, Reports, History, AI Telemetry
    # ------------------------------------------------------------------

    def save_execution(
        self,
        execution: Execution,
        output_storage_key: str | None = None,
        logs_storage_key: str | None = None,
    ) -> Execution:
        now = utc_now_iso()
        with self.db.session() as sess:
            ver = sess.get(NotebookVersionORM, execution.version_id)
            if ver is None:
                raise NotFoundError(f"Version '{execution.version_id}' not found.")

            ex_row = ExecutionORM(
                id=execution.execution_id,
                version_id=execution.version_id,
                status=execution.status,
                duration_ms=execution.duration_ms,
                total_code_cells=execution.total_code_cells,
                completed_code_cells=execution.completed_code_cells,
                failed_cell_id=execution.failed_cell_id,
                error=execution.error,
                output_storage_key=output_storage_key,
                logs_storage_key=logs_storage_key,
                created_at=now,
            )
            sess.add(ex_row)
            sess.flush()

            cell_rows: list[CellExecutionResultORM] = []
            for cell in execution.cells:
                cr = CellExecutionResultORM(
                    id=new_uuid(),
                    execution_id=execution.execution_id,
                    cell_id=cell.cell_id,
                    status=cell.status,
                    duration_ms=cell.duration_ms,
                    error=cell.error,
                    output_excerpt=cell.output_excerpt,
                    created_at=now,
                )
                sess.add(cr)
                cell_rows.append(cr)

            env_row: EnvironmentSnapshotORM | None = None
            if execution.environment is not None:
                env_row = EnvironmentSnapshotORM(
                    id=new_uuid(),
                    execution_id=execution.execution_id,
                    image_id=execution.environment.image_id,
                    python_version=execution.environment.python_version,
                    platform=execution.environment.platform,
                    packages_json=dict(execution.environment.packages),
                    network_enabled=bool(execution.environment.network_enabled),
                    resource_hashes_json=dict(execution.environment.resource_hashes),
                    created_at=now,
                )
                sess.add(env_row)

            sess.flush()
            return _orm_to_execution(ex_row, cell_rows, env_row)

    def get_execution(self, execution_id: str) -> Execution:
        ex, _, _, _ = self.get_execution_with_meta(execution_id)
        return ex

    def get_execution_with_meta(
        self, execution_id: str
    ) -> tuple[Execution, str, str | None, str | None]:
        """Return (Execution, notebook_id, output_storage_key, logs_storage_key)."""
        with self.db.session() as sess:
            ex_row = sess.get(ExecutionORM, execution_id)
            if ex_row is None:
                raise NotFoundError(f"Execution '{execution_id}' not found.")
            ver = sess.get(NotebookVersionORM, ex_row.version_id)
            if ver is None:
                raise NotFoundError(f"Version '{ex_row.version_id}' not found.")
            cells = list(
                sess.scalars(
                    select(CellExecutionResultORM)
                    .where(CellExecutionResultORM.execution_id == execution_id)
                    .order_by(CellExecutionResultORM.created_at, CellExecutionResultORM.id)
                )
            )
            env = sess.scalar(
                select(EnvironmentSnapshotORM).where(
                    EnvironmentSnapshotORM.execution_id == execution_id
                )
            )
            return (
                _orm_to_execution(ex_row, cells, env),
                ver.notebook_id,
                ex_row.output_storage_key,
                ex_row.logs_storage_key,
            )

    def get_baseline_execution_for_notebook(self, notebook_id: str) -> Execution | None:
        """Find the latest execution on the notebook's original version, if any."""
        with self.db.session() as sess:
            nb = self._get_notebook_orm(sess, notebook_id)
            if nb.original_version_id is None:
                return None
            ex_row = sess.scalar(
                select(ExecutionORM)
                .where(ExecutionORM.version_id == nb.original_version_id)
                .order_by(ExecutionORM.created_at.desc())
                .limit(1)
            )
            if ex_row is None:
                return None
            cells = list(
                sess.scalars(
                    select(CellExecutionResultORM)
                    .where(CellExecutionResultORM.execution_id == ex_row.id)
                    .order_by(CellExecutionResultORM.created_at, CellExecutionResultORM.id)
                )
            )
            env = sess.scalar(
                select(EnvironmentSnapshotORM).where(
                    EnvironmentSnapshotORM.execution_id == ex_row.id
                )
            )
            return _orm_to_execution(ex_row, cells, env)

    def save_verification(
        self, analysis_id: str, verification: Verification
    ) -> Verification:
        now = utc_now_iso()
        with self.db.session() as sess:
            existing = sess.scalar(
                select(VerificationResultORM).where(
                    VerificationResultORM.execution_id == verification.execution_id,
                    VerificationResultORM.analysis_id == analysis_id,
                )
            )
            checks_dicts = [c.model_dump() for c in verification.checks]
            if existing is not None:
                existing.baseline_execution_id = verification.baseline_execution_id
                existing.execution_reproducibility = verification.execution_reproducibility
                existing.scientific_result_reproducibility = (
                    verification.scientific_result_reproducibility
                )
                existing.checks_json = checks_dicts
            else:
                sess.add(
                    VerificationResultORM(
                        id=new_uuid(),
                        execution_id=verification.execution_id,
                        analysis_id=analysis_id,
                        baseline_execution_id=verification.baseline_execution_id,
                        execution_reproducibility=verification.execution_reproducibility,
                        scientific_result_reproducibility=verification.scientific_result_reproducibility,
                        checks_json=checks_dicts,
                        created_at=now,
                    )
                )
            return verification

    def get_verification(
        self, notebook_id: str, execution_id: str, analysis_id: str
    ) -> Verification | None:
        with self.db.session() as sess:
            row = sess.scalar(
                select(VerificationResultORM).where(
                    VerificationResultORM.execution_id == execution_id,
                    VerificationResultORM.analysis_id == analysis_id,
                )
            )
            if row is None:
                return None
            ex = sess.get(ExecutionORM, execution_id)
            an = sess.get(AnalysisORM, analysis_id)
            if ex is None or an is None:
                return None
            ex_ver = sess.get(NotebookVersionORM, ex.version_id)
            an_ver = sess.get(NotebookVersionORM, an.version_id)
            if (
                ex_ver is None
                or an_ver is None
                or ex_ver.notebook_id != notebook_id
                or an_ver.notebook_id != notebook_id
            ):
                raise NotFoundError("Execution or analysis does not belong to this notebook.")

            return Verification(
                version_id=ex.version_id,
                execution_id=row.execution_id,
                baseline_execution_id=row.baseline_execution_id,
                execution_reproducibility=row.execution_reproducibility,  # type: ignore[arg-type]
                scientific_result_reproducibility=row.scientific_result_reproducibility,  # type: ignore[arg-type]
                checks=[Check.model_validate(c) for c in (row.checks_json or [])],
            )

    def save_report(self, report: Report, artifact_keys: dict[str, str]) -> None:
        now = utc_now_iso()
        with self.db.session() as sess:
            existing = sess.scalar(
                select(ReportORM).where(
                    ReportORM.execution_id == report.execution.execution_id,
                    ReportORM.analysis_id == report.analysis_id,
                )
            )
            report_dict = report.model_dump()
            if existing is not None:
                existing.report_json = report_dict
                existing.html_storage_key = artifact_keys["html_storage_key"]
                existing.package_storage_key = artifact_keys.get("package_storage_key")
            else:
                sess.add(
                    ReportORM(
                        id=new_uuid(),
                        execution_id=report.execution.execution_id,
                        analysis_id=report.analysis_id,
                        report_json=report_dict,
                        html_storage_key=artifact_keys["html_storage_key"],
                        package_storage_key=artifact_keys.get("package_storage_key"),
                        created_at=now,
                    )
                )

    def get_report(
        self, notebook_id: str, execution_id: str, analysis_id: str
    ) -> tuple[Report, dict[str, str | None]] | None:
        with self.db.session() as sess:
            row = sess.scalar(
                select(ReportORM).where(
                    ReportORM.execution_id == execution_id,
                    ReportORM.analysis_id == analysis_id,
                )
            )
            if row is None:
                return None
            report = Report.model_validate(row.report_json)
            if report.notebook_id != notebook_id:
                raise NotFoundError("Report does not belong to this notebook.")
            return report, {
                "html_storage_key": row.html_storage_key,
                "package_storage_key": row.package_storage_key,
            }

    def get_history(self, notebook_id: str) -> dict[str, list[Any]]:
        with self.db.session() as sess:
            self._get_notebook_orm(sess, notebook_id)
            version_rows = list(
                sess.scalars(
                    select(NotebookVersionORM)
                    .where(NotebookVersionORM.notebook_id == notebook_id)
                    .order_by(NotebookVersionORM.created_at.asc())
                )
            )
            version_ids = [v.id for v in version_rows]
            analyses_rows: list[AnalysisORM] = []
            execution_rows: list[ExecutionORM] = []
            if version_ids:
                analyses_rows = list(
                    sess.scalars(
                        select(AnalysisORM)
                        .where(AnalysisORM.version_id.in_(version_ids))
                        .order_by(AnalysisORM.created_at.asc())
                    )
                )
                execution_rows = list(
                    sess.scalars(
                        select(ExecutionORM)
                        .where(ExecutionORM.version_id.in_(version_ids))
                        .order_by(ExecutionORM.created_at.asc())
                    )
                )

            executions: list[Execution] = []
            if execution_rows:
                ex_ids = [e.id for e in execution_rows]
                cell_rows = list(
                    sess.scalars(
                        select(CellExecutionResultORM)
                        .where(CellExecutionResultORM.execution_id.in_(ex_ids))
                        .order_by(CellExecutionResultORM.created_at, CellExecutionResultORM.id)
                    )
                )
                env_rows = list(
                    sess.scalars(
                        select(EnvironmentSnapshotORM).where(
                            EnvironmentSnapshotORM.execution_id.in_(ex_ids)
                        )
                    )
                )
                cells_by_ex: dict[str, list[CellExecutionResultORM]] = {eid: [] for eid in ex_ids}
                for c in cell_rows:
                    cells_by_ex[c.execution_id].append(c)
                env_by_ex = {e.execution_id: e for e in env_rows}
                executions = [
                    _orm_to_execution(e, cells_by_ex[e.id], env_by_ex.get(e.id))
                    for e in execution_rows
                ]

            return {
                "versions": [_orm_to_version(v) for v in version_rows],
                "analyses": [_orm_to_analysis(a) for a in analyses_rows],
                "executions": executions,
            }

    def save_ai_request(
        self,
        analysis_id: str,
        model: str,
        prompt_version: str,
        status: str,
        latency_ms: int,
        input_tokens: int | None,
        output_tokens: int | None,
        request_count: int,
        error_code: str | None = None,
    ) -> None:
        with self.db.session() as sess:
            sess.add(
                AIRequestORM(
                    id=new_uuid(),
                    analysis_id=analysis_id,
                    model=model,
                    prompt_version=prompt_version,
                    status=status,
                    latency_ms=max(0, latency_ms),
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    request_count=max(0, request_count),
                    error_code=error_code,
                    created_at=utc_now_iso(),
                )
            )

    def get_latest_analysis_for_notebook(self, notebook_id: str) -> Analysis | None:
        with self.db.session() as sess:
            self._get_notebook_orm(sess, notebook_id)
            version_ids = list(
                sess.scalars(
                    select(NotebookVersionORM.id).where(
                        NotebookVersionORM.notebook_id == notebook_id
                    )
                )
            )
            if not version_ids:
                return None
            row = sess.scalar(
                select(AnalysisORM)
                .where(AnalysisORM.version_id.in_(version_ids))
                .order_by(AnalysisORM.created_at.desc())
                .limit(1)
            )
            return _orm_to_analysis(row) if row is not None else None

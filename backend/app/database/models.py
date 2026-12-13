"""SQLAlchemy 2 ORM models matching BACKEND.md section 8.2 (Owner: Member 2)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.db import Base


def utc_now_iso() -> str:
    """Return current UTC timestamp in canonical ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class NotebookORM(Base):
    __tablename__ = "notebooks"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    original_version_id: Mapped[str | None] = mapped_column(
        Text,
        ForeignKey("notebook_versions.id", use_alter=True, name="fk_notebooks_original_version"),
        nullable=True,
        index=True,
    )
    current_version_id: Mapped[str | None] = mapped_column(
        Text,
        ForeignKey("notebook_versions.id", use_alter=True, name="fk_notebooks_current_version"),
        nullable=True,
        index=True,
    )
    total_cells: Mapped[int] = mapped_column(Integer, nullable=False)
    code_cells: Mapped[int] = mapped_column(Integer, nullable=False)
    markdown_cells: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint("total_cells >= 0", name="ck_notebooks_total_cells_nonneg"),
        CheckConstraint("code_cells >= 0", name="ck_notebooks_code_cells_nonneg"),
        CheckConstraint("markdown_cells >= 0", name="ck_notebooks_markdown_cells_nonneg"),
        Index("ix_notebooks_created_at", "created_at"),
    )


class NotebookVersionORM(Base):
    __tablename__ = "notebook_versions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    notebook_id: Mapped[str] = mapped_column(
        Text, ForeignKey("notebooks.id"), nullable=False, index=True
    )
    parent_version_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("notebook_versions.id"), nullable=True, index=True
    )
    storage_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    cells_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class UploadedFileORM(Base):
    __tablename__ = "uploaded_files"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    notebook_id: Mapped[str] = mapped_column(
        Text, ForeignKey("notebooks.id"), nullable=False, index=True
    )
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    __table_args__ = (
        UniqueConstraint("notebook_id", "relative_path", name="uq_uploaded_files_nb_relpath"),
        CheckConstraint("size_bytes >= 0", name="ck_uploaded_files_size_nonneg"),
    )


class AnalysisORM(Base):
    __tablename__ = "analyses"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    version_id: Mapped[str] = mapped_column(
        Text, ForeignKey("notebook_versions.id"), nullable=False, index=True
    )
    baseline_execution_id: Mapped[str | None] = mapped_column(
        Text,
        ForeignKey("executions.id", use_alter=True, name="fk_analyses_baseline_execution"),
        nullable=True,
        index=True,
    )
    parent_analysis_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("analyses.id"), nullable=True, index=True
    )
    ai_status: Mapped[str] = mapped_column(Text, nullable=False)
    warnings_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    repair_round: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint(
            "ai_status IN ('completed', 'unavailable', 'skipped', 'invalid_response')",
            name="ck_analyses_ai_status",
        ),
        CheckConstraint("repair_round >= 0 AND repair_round <= 2", name="ck_analyses_repair_round"),
        Index("ix_analyses_version_created", "version_id", "created_at"),
    )


class IssueORM(Base):
    __tablename__ = "issues"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    analysis_id: Mapped[str] = mapped_column(
        Text, ForeignKey("analyses.id"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        Text, ForeignKey("notebook_versions.id"), nullable=False, index=True
    )
    category: Mapped[str] = mapped_column(Text, nullable=False)
    cell_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    cell_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint(
            "category IN ('undefined_variable', 'execution_order', 'execution_count', "
            "'hardcoded_path', 'missing_dependency', 'missing_resource', 'randomness', "
            "'external_resource', 'unsupported_syntax', 'other')",
            name="ck_issues_category",
        ),
        CheckConstraint("severity IN ('low', 'medium', 'high')", name="ck_issues_severity"),
        CheckConstraint(
            "status IN ('potential', 'confirmed_failure', 'resolved', 'unresolved', 'not_tested')",
            name="ck_issues_status",
        ),
        CheckConstraint("source IN ('static', 'ai', 'runtime')", name="ck_issues_source"),
        CheckConstraint("cell_index IS NULL OR cell_index >= 0", name="ck_issues_cell_index_nonneg"),
    )


class RepairORM(Base):
    __tablename__ = "repairs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    issue_id: Mapped[str] = mapped_column(
        Text, ForeignKey("issues.id"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        Text, ForeignKey("notebook_versions.id"), nullable=False, index=True
    )
    original_operations_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    operations_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    assumptions_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    decision: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    reviewed_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    applied_version_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("notebook_versions.id"), nullable=True, index=True
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint(
            "decision IN ('pending', 'accepted', 'rejected', 'edited')",
            name="ck_repairs_decision",
        ),
    )


class ExecutionORM(Base):
    __tablename__ = "executions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    version_id: Mapped[str] = mapped_column(
        Text, ForeignKey("notebook_versions.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_code_cells: Mapped[int] = mapped_column(Integer, nullable=False)
    completed_code_cells: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_cell_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_storage_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    logs_storage_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'passed', 'failed', 'timeout', 'blocked', 'error')",
            name="ck_executions_status",
        ),
        CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="ck_executions_duration_nonneg"),
        CheckConstraint("total_code_cells >= 0", name="ck_executions_total_cells_nonneg"),
        CheckConstraint("completed_code_cells >= 0", name="ck_executions_completed_cells_nonneg"),
        CheckConstraint(
            "completed_code_cells <= total_code_cells",
            name="ck_executions_completed_le_total",
        ),
        Index("ix_executions_version_created", "version_id", "created_at"),
    )


class CellExecutionResultORM(Base):
    __tablename__ = "cell_execution_results"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    execution_id: Mapped[str] = mapped_column(
        Text, ForeignKey("executions.id"), nullable=False, index=True
    )
    cell_id: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    __table_args__ = (
        UniqueConstraint("execution_id", "cell_id", name="uq_cell_exec_results_exec_cell"),
        CheckConstraint("status IN ('passed', 'failed', 'not_run')", name="ck_cell_exec_status"),
        CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="ck_cell_exec_duration_nonneg"),
    )


class EnvironmentSnapshotORM(Base):
    __tablename__ = "environment_snapshots"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    execution_id: Mapped[str] = mapped_column(
        Text, ForeignKey("executions.id"), nullable=False, unique=True, index=True
    )
    image_id: Mapped[str] = mapped_column(Text, nullable=False)
    python_version: Mapped[str] = mapped_column(Text, nullable=False)
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    packages_json: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False)
    network_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    resource_hashes_json: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)


class VerificationResultORM(Base):
    __tablename__ = "verification_results"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    execution_id: Mapped[str] = mapped_column(
        Text, ForeignKey("executions.id"), nullable=False, index=True
    )
    analysis_id: Mapped[str] = mapped_column(
        Text, ForeignKey("analyses.id"), nullable=False, index=True
    )
    baseline_execution_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("executions.id"), nullable=True, index=True
    )
    execution_reproducibility: Mapped[str] = mapped_column(Text, nullable=False)
    scientific_result_reproducibility: Mapped[str] = mapped_column(Text, nullable=False)
    checks_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    __table_args__ = (
        UniqueConstraint("execution_id", "analysis_id", name="uq_verification_exec_analysis"),
        CheckConstraint(
            "execution_reproducibility IN ('passed', 'failed', 'not_tested')",
            name="ck_verification_exec_repro",
        ),
        CheckConstraint(
            "scientific_result_reproducibility IN ('passed', 'failed', 'not_tested')",
            name="ck_verification_sci_repro",
        ),
    )


class ReportORM(Base):
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    execution_id: Mapped[str] = mapped_column(
        Text, ForeignKey("executions.id"), nullable=False, index=True
    )
    analysis_id: Mapped[str] = mapped_column(
        Text, ForeignKey("analyses.id"), nullable=False, index=True
    )
    report_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    html_storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    package_storage_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    __table_args__ = (
        UniqueConstraint("execution_id", "analysis_id", name="uq_reports_exec_analysis"),
    )


class JobORM(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    notebook_id: Mapped[str] = mapped_column(
        Text, ForeignKey("notebooks.id"), nullable=False, index=True
    )
    version_id: Mapped[str] = mapped_column(
        Text, ForeignKey("notebook_versions.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    request_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("kind IN ('analyze', 'execute', 'reanalyze')", name="ck_jobs_kind"),
        CheckConstraint("status IN ('queued', 'running', 'completed', 'failed')", name="ck_jobs_status"),
        Index("ix_jobs_status_created", "status", "created_at"),
    )


class AIRequestORM(Base):
    __tablename__ = "ai_requests"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    analysis_id: Mapped[str] = mapped_column(
        Text, ForeignKey("analyses.id"), nullable=False, index=True
    )
    model: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_iso)

    __table_args__ = (
        CheckConstraint("latency_ms >= 0", name="ck_ai_requests_latency_nonneg"),
        CheckConstraint("input_tokens IS NULL OR input_tokens >= 0", name="ck_ai_requests_in_tok_nonneg"),
        CheckConstraint("output_tokens IS NULL OR output_tokens >= 0", name="ck_ai_requests_out_tok_nonneg"),
        CheckConstraint("request_count >= 0", name="ck_ai_requests_count_nonneg"),
    )

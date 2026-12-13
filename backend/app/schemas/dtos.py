"""Canonical Pydantic v2 DTOs and internal subsystem contracts.

Normative source of truth:
- Public REST DTOs & envelopes: BACKEND.md (sections 3 & 4)
- Internal AI contracts: AI_ENGINE.md (section 3)
- Internal Sandbox contracts: SANDBOX_VERIFICATION.md (section 2)

Any breaking change to these models must be agreed upon by all four owners
and reflected in BACKEND.md, frontend/src/types/api.ts, and mocks/tests.
"""

from __future__ import annotations

from typing import Annotated, Any, Generic, Literal, TypeVar, Union
from pydantic import BaseModel, ConfigDict, Field

ID = str
T = TypeVar("T")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Enumerations / Literals (BACKEND.md Section 3 & 4)
# ---------------------------------------------------------------------------

CellType = Literal["code", "markdown", "raw"]

IssueCategory = Literal[
    "undefined_variable",
    "execution_order",
    "execution_count",
    "hardcoded_path",
    "missing_dependency",
    "missing_resource",
    "randomness",
    "external_resource",
    "unsupported_syntax",
    "other",
]

Severity = Literal["low", "medium", "high"]

IssueStatus = Literal[
    "potential",
    "confirmed_failure",
    "resolved",
    "unresolved",
    "not_tested",
]

IssueSource = Literal["static", "ai", "runtime"]

RepairDecision = Literal["pending", "accepted", "rejected", "edited"]

CellExecutionStatus = Literal["passed", "failed", "not_run"]

ExecutionStatus = Literal[
    "queued",
    "running",
    "passed",
    "failed",
    "timeout",
    "blocked",
    "error",
]

CheckStatus = Literal["passed", "failed", "not_tested"]

AIStatus = Literal["completed", "unavailable", "skipped", "invalid_response"]

JobStatus = Literal["queued", "running", "completed", "failed"]


# ---------------------------------------------------------------------------
# Shared Public DTOs (BACKEND.md Section 3)
# ---------------------------------------------------------------------------


class Cell(StrictModel):
    cell_id: ID
    cell_index: int = Field(ge=0)
    cell_type: CellType
    source: str
    execution_count: int | None
    saved_outputs: list[Any] = Field(default_factory=list)


class FileInfo(StrictModel):
    file_id: ID
    relative_path: str
    size_bytes: int = Field(ge=0)
    sha256: str


class Version(StrictModel):
    version_id: ID
    notebook_id: ID
    parent_version_id: ID | None
    sha256: str
    created_at: str


class Notebook(StrictModel):
    notebook_id: ID
    filename: str
    original_version_id: ID
    current_version_id: ID
    total_cells: int = Field(ge=0)
    code_cells: int = Field(ge=0)
    markdown_cells: int = Field(ge=0)
    created_at: str
    files: list[FileInfo] = Field(default_factory=list)


class Issue(StrictModel):
    issue_id: ID
    analysis_id: ID
    version_id: ID
    category: IssueCategory
    cell_id: ID | None
    cell_index: int | None = Field(default=None, ge=0)
    severity: Severity
    status: IssueStatus
    source: IssueSource
    message: str
    evidence: list[str] = Field(default_factory=list)
    explanation: str | None
    repair_ids: list[ID] = Field(default_factory=list)


class ReplaceCellOperation(StrictModel):
    op: Literal["replace_cell"]
    cell_id: ID
    expected_source_sha256: str
    replacement_source: str


class MoveCellOperation(StrictModel):
    op: Literal["move_cell"]
    cell_id: ID
    before_cell_id: ID
    expected_source_sha256: str


Operation = Annotated[
    Union[ReplaceCellOperation, MoveCellOperation],
    Field(discriminator="op"),
]


class Repair(StrictModel):
    repair_id: ID
    issue_id: ID
    version_id: ID
    operations: list[Operation]
    explanation: str
    assumptions: list[str] = Field(default_factory=list)
    decision: RepairDecision
    applied_version_id: ID | None


class Environment(StrictModel):
    image_id: str
    python_version: str
    platform: str
    packages: dict[str, str]
    network_enabled: bool
    resource_hashes: dict[str, str]


class CellResult(StrictModel):
    cell_id: ID
    status: CellExecutionStatus
    duration_ms: int | None = Field(default=None, ge=0)
    error: str | None
    output_excerpt: str | None


class Execution(StrictModel):
    execution_id: ID
    version_id: ID
    status: ExecutionStatus
    duration_ms: int | None = Field(default=None, ge=0)
    total_code_cells: int = Field(ge=0)
    completed_code_cells: int = Field(ge=0)
    failed_cell_id: ID | None
    error: str | None
    cells: list[CellResult] = Field(default_factory=list)
    environment: Environment | None


class Check(StrictModel):
    check_id: ID
    issue_id: ID | None
    name: str
    status: CheckStatus
    evidence: list[str] = Field(default_factory=list)


class Verification(StrictModel):
    version_id: ID
    execution_id: ID
    baseline_execution_id: ID | None
    execution_reproducibility: CheckStatus
    scientific_result_reproducibility: CheckStatus
    checks: list[Check] = Field(default_factory=list)


class Analysis(StrictModel):
    analysis_id: ID
    version_id: ID
    baseline_execution_id: ID | None
    ai_status: AIStatus
    warnings: list[str] = Field(default_factory=list)


class JobResult(StrictModel):
    analysis_id: ID | None = None
    execution_id: ID | None = None


class JobError(StrictModel):
    code: str
    message: str


class Job(StrictModel):
    job_id: ID
    status: JobStatus
    stage: str
    result: JobResult | None
    error: JobError | None


class Report(StrictModel):
    notebook_id: ID
    version_id: ID
    analysis_id: ID
    baseline: Execution | None
    execution: Execution
    verification: Verification
    issues: list[Issue] = Field(default_factory=list)
    repairs: list[Repair] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    summary: str
    artifacts: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# API Envelopes & Request Payloads (BACKEND.md Section 4)
# ---------------------------------------------------------------------------


class ApiError(StrictModel):
    code: str
    message: str


class ApiResponse(BaseModel, Generic[T]):
    success: bool
    data: T | None = None
    error: ApiError | None = None


class HealthData(StrictModel):
    status: Literal["ok"]
    sandbox_available: bool
    ai_configured: bool


class AnalyzeRequest(StrictModel):
    version_id: ID
    run_baseline: bool
    allow_ai: bool


class ReviewRepairRequest(StrictModel):
    decision: Literal["accepted", "rejected", "edited"]
    operations: list[Operation] | None = None


class ApplyRepairsRequest(StrictModel):
    version_id: ID
    repair_ids: list[ID] = Field(min_length=1)


class ExecuteRequest(StrictModel):
    version_id: ID


class ReanalyzeRequest(StrictModel):
    analysis_id: ID
    execution_id: ID
    allow_ai: Literal[True]


# ---------------------------------------------------------------------------
# Internal AI Engine Contracts (AI_ENGINE.md Section 3)
# ---------------------------------------------------------------------------


class AIContext(StrictModel):
    notebook_id: ID
    version_id: ID
    cells: list[Cell]
    static_findings: list[Issue]
    available_files: list[FileInfo]
    environment: Environment | None
    execution: Execution | None
    prior_repairs: list[Repair]
    allow_ai: bool


class AIProposal(StrictModel):
    existing_issue_id: ID | None
    category: IssueCategory
    cell_id: ID | None
    severity: Severity
    message: str
    evidence: list[str] = Field(default_factory=list)
    explanation: str
    assumptions: list[str] = Field(default_factory=list)
    operations: list[Operation] = Field(default_factory=list)


class AIUsage(StrictModel):
    model: str
    latency_ms: int = Field(ge=0)
    input_tokens: int | None
    output_tokens: int | None
    request_count: int = Field(ge=0)


class AIResult(StrictModel):
    status: AIStatus
    summary: str | None
    proposals: list[AIProposal] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    usage: AIUsage | None


# ---------------------------------------------------------------------------
# Internal Sandbox & Execution Contracts (SANDBOX_VERIFICATION.md Section 2)
# ---------------------------------------------------------------------------


class ResourceRef(StrictModel):
    file_id: ID
    relative_path: str
    storage_key: str
    sha256: str


class ExecutionRequest(StrictModel):
    execution_id: ID
    version_id: ID
    notebook_storage_key: str
    resources: list[ResourceRef] = Field(default_factory=list)
    profile: str = "cpu-ml"
    image_id: str
    cell_timeout_seconds: int = Field(gt=0)
    run_timeout_seconds: int = Field(gt=0)
    memory: str
    cpus: float | int = Field(gt=0)
    pids: int = Field(gt=0)


class ExecutionControllerResult(StrictModel):
    execution: Execution
    executed_notebook_artifact_path: str | None = None
    logs_artifact_path: str | None = None

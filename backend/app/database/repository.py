"""Typed repository interface returning shared DTOs (Owner: Member 2)."""

from app.schemas.dtos import (
    Analysis,
    Cell,
    Execution,
    Issue,
    Job,
    Notebook,
    Operation,
    Repair,
    RepairDecision,
    Report,
    Verification,
    Version,
)


def create_notebook(metadata: dict, original_version: dict, files: list[dict]) -> Notebook:
    raise NotImplementedError


def get_notebook(notebook_id: str) -> Notebook:
    raise NotImplementedError


def list_notebooks() -> list[Notebook]:
    raise NotImplementedError


def get_version(version_id: str) -> Version:
    raise NotImplementedError


def get_cells(version_id: str) -> list[Cell]:
    raise NotImplementedError


def create_analysis(
    version_id: str,
    baseline_id: str | None,
    parent_id: str | None,
    ai_status: str,
    warnings: list[str],
) -> Analysis:
    raise NotImplementedError


def save_findings(analysis_id: str, issues: list[Issue], repairs: list[Repair]) -> None:
    raise NotImplementedError


def get_issues(analysis_id: str) -> list[Issue]:
    raise NotImplementedError


def get_repairs(analysis_id: str) -> list[Repair]:
    raise NotImplementedError


def review_repair(
    repair_id: str,
    decision: RepairDecision,
    operations: list[Operation] | None = None,
) -> Repair:
    raise NotImplementedError


def commit_repaired_version(parent_id: str, version: dict, repair_ids: list[str]) -> Version:
    raise NotImplementedError


def create_job(notebook_id: str, version_id: str, kind: str, request: dict) -> Job:
    raise NotImplementedError


def claim_next_job() -> Job | None:
    raise NotImplementedError


def update_job(
    job_id: str,
    status: str,
    stage: str,
    result: dict | None = None,
    error: dict | None = None,
) -> Job:
    raise NotImplementedError


def save_execution(execution: Execution) -> Execution:
    raise NotImplementedError


def get_execution(execution_id: str) -> Execution:
    raise NotImplementedError


def save_verification(analysis_id: str, verification: Verification) -> None:
    raise NotImplementedError


def save_report(report: Report, artifact_keys: dict[str, str]) -> None:
    raise NotImplementedError


def get_history(notebook_id: str) -> dict:
    raise NotImplementedError

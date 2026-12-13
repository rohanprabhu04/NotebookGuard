"""Trusted execution controller running outside the container (Owner: Member 4)."""

from app.schemas.dtos import ExecutionControllerResult, ResourceRef, Version


def execute_version(
    version: Version,
    files: list[ResourceRef],
    profile: str = "cpu-ml",
    execution_id: str | None = None,
) -> ExecutionControllerResult:
    """Execute a validated notebook version in an isolated disposable container."""
    raise NotImplementedError("execute_version not implemented yet")

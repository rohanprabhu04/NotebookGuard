"""Evidence-based report builder (Owner: Member 2)."""

from app.schemas.dtos import Analysis, Execution, Notebook, Report, Verification


def build_report(
    notebook: Notebook,
    analysis: Analysis,
    execution: Execution,
    verification: Verification,
) -> Report:
    """Assemble Report DTO from persisted analysis, execution, and verification evidence."""
    raise NotImplementedError("build_report not implemented yet")

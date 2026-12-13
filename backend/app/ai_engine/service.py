"""Public internal interface for the AI engine (Owner: Member 3)."""

from app.schemas.dtos import AIContext, AIResult


def analyze(context: AIContext) -> AIResult:
    """Analyze notebook context and return validated proposals (no DB/file writes)."""
    raise NotImplementedError("AI analyze not implemented yet")


def analyze_failure(context: AIContext) -> AIResult:
    """Analyze a failed execution and return validated repair proposals."""
    raise NotImplementedError("AI analyze_failure not implemented yet")


def summarize(report_facts: dict) -> str:
    """Optional report summary generated strictly from verified report facts."""
    raise NotImplementedError("AI summarize not implemented yet")

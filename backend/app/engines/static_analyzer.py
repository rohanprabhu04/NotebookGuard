"""AST + Ruff + dependency static analyzer (Owner: Member 2)."""

from app.schemas.dtos import Cell, Environment, FileInfo, Issue


def analyze_static(
    cells: list[Cell],
    files: list[FileInfo],
    environment: Environment | None,
) -> list[Issue]:
    """Run static and dependency checks against the target sandbox environment."""
    raise NotImplementedError("analyze_static not implemented yet")

"""Jupyter nbformat v4 parser (Owner: Member 2)."""

from pathlib import Path
from app.schemas.dtos import Cell


def parse_notebook(path: Path) -> list[Cell]:
    """Parse an .ipynb file into canonical Cell DTOs without executing code."""
    raise NotImplementedError("parse_notebook not implemented yet")

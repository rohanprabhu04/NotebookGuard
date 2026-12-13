"""Target sandbox image environment inventory manager (Owner: Member 4)."""

from app.schemas.dtos import Environment


def get_environment(profile: str = "cpu-ml") -> Environment:
    """Inspect the target sandbox image (not the Flask host interpreter)."""
    raise NotImplementedError("get_environment not implemented yet")

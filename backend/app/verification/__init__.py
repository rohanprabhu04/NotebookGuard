"""Independent verification package running outside the container (Owner: Member 4)."""

from .comparator import compare_numerical_results
from .verifier import verify

__all__ = ["compare_numerical_results", "verify"]

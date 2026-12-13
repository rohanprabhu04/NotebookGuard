"""Optional explicit numerical/metric comparison with documented tolerance (Owner: Member 4)."""

from __future__ import annotations

import math
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from app.schemas.dtos import Check, CheckStatus

try:
    import numpy as np  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - numpy is optional in backend env
    np = None  # type: ignore[assignment]

_MAX_EVIDENCE_ITEMS = 25


def _is_real_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _is_numpy_value(val: Any) -> bool:
    if np is None:
        return False
    return isinstance(val, (np.ndarray, np.generic))


def _validate_tolerances(rel_tol: float, abs_tol: float) -> tuple[float, float]:
    if not _is_real_number(rel_tol) or not math.isfinite(float(rel_tol)) or float(rel_tol) < 0:
        raise ValueError(f"rel_tol must be a finite non-negative number, got {rel_tol!r}.")
    if not _is_real_number(abs_tol) or not math.isfinite(float(abs_tol)) or float(abs_tol) < 0:
        raise ValueError(f"abs_tol must be a finite non-negative number, got {abs_tol!r}.")
    return float(rel_tol), float(abs_tol)


def _numpy_max_diff(arr_a: Any, arr_b: Any) -> float:
    """Compute max finite absolute difference without triggering inf - inf -> NaN."""
    assert np is not None
    finite_mask = np.isfinite(arr_a) & np.isfinite(arr_b)
    if bool(np.any(finite_mask)):
        return float(np.max(np.abs(arr_a[finite_mask] - arr_b[finite_mask])))
    return 0.0 if bool(np.array_equal(arr_a, arr_b)) else float("inf")


def _compare_pair(
    name: str,
    base_val: Any,
    target_val: Any,
    *,
    rel_tol: float,
    abs_tol: float,
) -> tuple[CheckStatus, str, float]:
    """Compare two metric values (scalar, sequence, or optional NumPy array)."""
    if _is_numpy_value(base_val) or _is_numpy_value(target_val):
        assert np is not None
        try:
            arr_a = np.asarray(base_val, dtype=float)
            arr_b = np.asarray(target_val, dtype=float)
        except (TypeError, ValueError):
            return "not_tested", f"Metric '{name}' is non-numeric and cannot be compared.", 0.0
        if arr_a.shape != arr_b.shape:
            return (
                "failed",
                f"Metric '{name}' shape mismatch: baseline={arr_a.shape}, target={arr_b.shape}.",
                float("inf"),
            )
        if arr_a.size == 0:
            return "not_tested", f"Metric '{name}' is an empty array.", 0.0
        if bool(np.any(np.isnan(arr_a))) or bool(np.any(np.isnan(arr_b))):
            return "failed", f"Metric '{name}' contains NaN values.", float("nan")
        max_diff = _numpy_max_diff(arr_a, arr_b)
        if bool(np.allclose(arr_a, arr_b, rtol=rel_tol, atol=abs_tol, equal_nan=False)):
            return (
                "passed",
                f"Metric '{name}' array (shape={arr_a.shape}) matches within tolerance (max_diff={max_diff:.3e}).",
                max_diff,
            )
        return (
            "failed",
            f"Metric '{name}' array exceeds tolerance (max_diff={max_diff:.3e}, rel_tol={rel_tol}, abs_tol={abs_tol}).",
            max_diff,
        )

    if _is_real_number(base_val) and _is_real_number(target_val):
        a = float(base_val)
        b = float(target_val)
        if math.isnan(a) or math.isnan(b):
            return "failed", f"Metric '{name}' contains NaN (baseline={a}, target={b}).", float("nan")
        if math.isclose(a, b, rel_tol=rel_tol, abs_tol=abs_tol):
            diff = 0.0 if a == b else abs(a - b)
            return (
                "passed",
                f"Metric '{name}': baseline={a}, target={b}, diff={diff:.3e} (within tolerance).",
                diff,
            )
        diff = abs(a - b) if (math.isfinite(a) and math.isfinite(b)) else float("inf")
        return (
            "failed",
            f"Metric '{name}': baseline={a}, target={b}, diff={diff:.3e} exceeds tolerance (rel_tol={rel_tol}, abs_tol={abs_tol}).",
            diff,
        )

    if (
        isinstance(base_val, Sequence)
        and isinstance(target_val, Sequence)
        and not isinstance(base_val, (str, bytes, bytearray))
        and not isinstance(target_val, (str, bytes, bytearray))
    ):
        if len(base_val) != len(target_val):
            return (
                "failed",
                f"Metric '{name}' length mismatch: baseline={len(base_val)}, target={len(target_val)}.",
                float("inf"),
            )
        if len(base_val) == 0:
            return "not_tested", f"Metric '{name}' is an empty sequence.", 0.0
        max_diff = 0.0
        for idx, (item_a, item_b) in enumerate(zip(base_val, target_val)):
            sub_status, sub_msg, sub_diff = _compare_pair(
                f"{name}[{idx}]", item_a, item_b, rel_tol=rel_tol, abs_tol=abs_tol
            )
            if sub_status == "failed":
                return "failed", sub_msg, sub_diff
            if sub_status == "not_tested":
                return "not_tested", sub_msg, 0.0
            max_diff = max(max_diff, sub_diff)
        return (
            "passed",
            f"Metric '{name}' sequence (len={len(base_val)}) matches within tolerance (max_diff={max_diff:.3e}).",
            max_diff,
        )

    return (
        "not_tested",
        f"Metric '{name}' has unsupported or mismatched types ({type(base_val).__name__} vs {type(target_val).__name__}).",
        0.0,
    )


def _finalize_status(statuses: list[CheckStatus], has_missing_keys: bool) -> CheckStatus:
    if has_missing_keys or "failed" in statuses:
        return "failed"
    if "passed" in statuses and "not_tested" not in statuses:
        return "passed"
    return "not_tested"


def compare_numerical_results(
    baseline_metrics: Any,
    target_metrics: Any,
    *,
    rel_tol: float = 1e-6,
    abs_tol: float = 1e-9,
    check_name: str = "Numerical result comparison",
    issue_id: str | None = None,
) -> tuple[Check, CheckStatus]:
    """Compare explicit numerical reference metrics with documented relative/absolute tolerances."""
    rtol, atol = _validate_tolerances(rel_tol, abs_tol)
    tol_note = f"Documented tolerances: rel_tol={rtol}, abs_tol={atol}."

    if baseline_metrics is None or target_metrics is None:
        check = Check(
            check_id=str(uuid.uuid4()),
            issue_id=issue_id,
            name=check_name,
            status="not_tested",
            evidence=[
                "Baseline or target reference metrics are absent; numerical comparison not tested.",
                tol_note,
            ],
        )
        return check, "not_tested"

    if isinstance(baseline_metrics, Mapping) and isinstance(target_metrics, Mapping):
        if not baseline_metrics or not target_metrics:
            check = Check(
                check_id=str(uuid.uuid4()),
                issue_id=issue_id,
                name=check_name,
                status="not_tested",
                evidence=[
                    "Baseline or target metrics mapping is empty; numerical comparison not tested.",
                    tol_note,
                ],
            )
            return check, "not_tested"

        base_keys = set(baseline_metrics.keys())
        target_keys = set(target_metrics.keys())
        common_keys = sorted(base_keys & target_keys, key=str)
        missing_in_target = sorted(base_keys - target_keys, key=str)
        extra_in_target = sorted(target_keys - base_keys, key=str)

        if not common_keys:
            check = Check(
                check_id=str(uuid.uuid4()),
                issue_id=issue_id,
                name=check_name,
                status="not_tested",
                evidence=[
                    f"No overlapping metric keys between baseline ({sorted(base_keys, key=str)}) and target ({sorted(target_keys, key=str)}).",
                    tol_note,
                ],
            )
            return check, "not_tested"

        evidence: list[str] = [tol_note]
        statuses: list[CheckStatus] = []
        for key in common_keys:
            status, msg, _ = _compare_pair(
                str(key),
                baseline_metrics[key],
                target_metrics[key],
                rel_tol=rtol,
                abs_tol=atol,
            )
            statuses.append(status)
            if len(evidence) < _MAX_EVIDENCE_ITEMS:
                evidence.append(msg)

        if len(common_keys) >= _MAX_EVIDENCE_ITEMS:
            evidence.append(f"... ({len(common_keys)} total metrics compared)")

        if missing_in_target:
            evidence.append(
                f"Documented baseline metric(s) missing in target: {', '.join(map(str, missing_in_target))}."
            )
        if extra_in_target:
            evidence.append(
                f"Additional uncompared target metric(s): {', '.join(map(str, extra_in_target))}."
            )

        final_status = _finalize_status(statuses, has_missing_keys=bool(missing_in_target))
        check = Check(
            check_id=str(uuid.uuid4()),
            issue_id=issue_id,
            name=check_name,
            status=final_status,
            evidence=evidence,
        )
        return check, final_status

    if isinstance(baseline_metrics, Mapping) != isinstance(target_metrics, Mapping):
        check = Check(
            check_id=str(uuid.uuid4()),
            issue_id=issue_id,
            name=check_name,
            status="not_tested",
            evidence=[
                f"Incompatible metric containers ({type(baseline_metrics).__name__} vs {type(target_metrics).__name__}).",
                tol_note,
            ],
        )
        return check, "not_tested"

    status, msg, _ = _compare_pair(
        "value",
        baseline_metrics,
        target_metrics,
        rel_tol=rtol,
        abs_tol=atol,
    )
    check = Check(
        check_id=str(uuid.uuid4()),
        issue_id=issue_id,
        name=check_name,
        status=status,
        evidence=[tol_note, msg],
    )
    return check, status

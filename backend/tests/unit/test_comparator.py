"""Unit tests for optional numerical/metric comparator (Owner: Member 4)."""

from __future__ import annotations

import math

import pytest

from app.verification import comparator
from app.verification.comparator import compare_numerical_results


def test_absent_or_empty_metrics_return_not_tested():
    chk1, st1 = compare_numerical_results(None, {"acc": 0.9})
    assert st1 == "not_tested"
    assert chk1.status == "not_tested"

    chk2, st2 = compare_numerical_results({"acc": 0.9}, None)
    assert st2 == "not_tested"
    assert chk2.status == "not_tested"

    chk3, st3 = compare_numerical_results({}, {"acc": 0.9})
    assert st3 == "not_tested"
    assert chk3.status == "not_tested"


def test_matching_scalar_and_sequence_metrics_pass():
    baseline = {"accuracy": 0.9123456, "loss": 0.25, "preds": [1.0, 2.0, 3.0]}
    target = {"accuracy": 0.91234565, "loss": 0.25 + 1e-10, "preds": [1.0, 2.0 + 1e-8, 3.0]}

    chk, status = compare_numerical_results(baseline, target, rel_tol=1e-6, abs_tol=1e-9)
    assert status == "passed"
    assert chk.status == "passed"
    assert chk.issue_id is None
    assert any("rel_tol=1e-06" in ev for ev in chk.evidence)


def test_out_of_tolerance_metrics_fail():
    baseline = {"accuracy": 0.95, "rmse": 0.12}
    target = {"accuracy": 0.90, "rmse": 0.12}

    chk, status = compare_numerical_results(baseline, target, rel_tol=1e-6, abs_tol=1e-9)
    assert status == "failed"
    assert chk.status == "failed"
    assert any("accuracy" in ev and "exceeds tolerance" in ev for ev in chk.evidence)


def test_nan_sequence_length_mismatch_and_missing_keys_fail():
    chk_nan, st_nan = compare_numerical_results({"x": 1.0}, {"x": math.nan})
    assert st_nan == "failed"
    assert any("NaN" in ev for ev in chk_nan.evidence)

    chk_len, st_len = compare_numerical_results({"v": [1.0, 2.0]}, {"v": [1.0]})
    assert st_len == "failed"
    assert any("length mismatch" in ev for ev in chk_len.evidence)

    chk_missing, st_missing = compare_numerical_results(
        {"acc": 0.9, "f1": 0.8}, {"acc": 0.9}
    )
    assert st_missing == "failed"
    assert any("missing in target: f1" in ev for ev in chk_missing.evidence)


def test_disjoint_keys_booleans_and_incompatible_containers_return_not_tested():
    chk_disjoint, st_disjoint = compare_numerical_results({"a": 1.0}, {"b": 1.0})
    assert st_disjoint == "not_tested"
    assert chk_disjoint.status == "not_tested"

    # Booleans must not be coerced to numeric 0/1
    chk_bool, st_bool = compare_numerical_results({"flag": True}, {"flag": True})
    assert st_bool == "not_tested"
    assert chk_bool.status == "not_tested"

    chk_mismatch, st_mismatch = compare_numerical_results({"a": 1.0}, [1.0])
    assert st_mismatch == "not_tested"
    assert chk_mismatch.status == "not_tested"


def test_direct_scalar_and_sequence_comparison():
    chk_ok, st_ok = compare_numerical_results(1.0, 1.0 + 1e-10)
    assert st_ok == "passed"
    assert chk_ok.status == "passed"

    chk_bad, st_bad = compare_numerical_results([1.0, 2.0], [1.0, 2.5])
    assert st_bad == "failed"
    assert chk_bad.status == "failed"


def test_invalid_tolerances_raise_value_error():
    with pytest.raises(ValueError, match="rel_tol"):
        compare_numerical_results({"a": 1.0}, {"a": 1.0}, rel_tol=-1e-6)
    with pytest.raises(ValueError, match="abs_tol"):
        compare_numerical_results({"a": 1.0}, {"a": 1.0}, abs_tol=math.nan)
    with pytest.raises(ValueError, match="rel_tol"):
        compare_numerical_results({"a": 1.0}, {"a": 1.0}, rel_tol=True)  # type: ignore[arg-type]


def test_optional_numpy_array_branch_with_fake_numpy(monkeypatch):
    class FakeArray:
        def __init__(self, data):
            self.data = data
            self.shape = (len(data),)
            self.size = len(data)

        def __getitem__(self, item):
            if isinstance(item, FakeArray):
                return FakeArray([x for x, keep in zip(self.data, item.data) if keep])
            return self.data[item]

    class FakeNp:
        ndarray = FakeArray
        generic = ()

        @staticmethod
        def asarray(val, dtype=float):
            return val if isinstance(val, FakeArray) else FakeArray(list(val))

        @staticmethod
        def isnan(arr):
            return FakeArray([math.isnan(x) for x in arr.data])

        @staticmethod
        def isfinite(arr):
            return FakeArray([math.isfinite(x) for x in arr.data])

        @staticmethod
        def any(arr):
            return any(arr.data)

        @staticmethod
        def array_equal(a, b):
            return a.data == b.data

        @staticmethod
        def allclose(a, b, rtol=1e-6, atol=1e-9, equal_nan=False):
            return all(
                (math.isinf(x) and x == y) or math.isclose(x, y, rel_tol=rtol, abs_tol=atol)
                for x, y in zip(a.data, b.data)
            )

        @staticmethod
        def abs(arr):
            return FakeArray([abs(x) for x in arr.data])

        @staticmethod
        def max(arr):
            return max(arr.data)

    FakeArray.__and__ = lambda self, other: FakeArray(
        [a and b for a, b in zip(self.data, other.data)]
    )
    FakeArray.__sub__ = lambda self, other: FakeArray(
        [a - b for a, b in zip(self.data, other.data)]
    )

    monkeypatch.setattr(comparator, "np", FakeNp)
    chk_ok, st_ok = compare_numerical_results(
        {"weights": FakeArray([0.1, 0.2])},
        {"weights": FakeArray([0.1, 0.2 + 1e-10])},
    )
    assert st_ok == "passed"
    assert chk_ok.status == "passed"

    chk_fail, st_fail = compare_numerical_results(
        {"weights": FakeArray([0.1, 0.2])},
        {"weights": FakeArray([0.1, 0.5])},
    )
    assert st_fail == "failed"
    assert chk_fail.status == "failed"

    chk_empty, st_empty = compare_numerical_results(
        {"weights": FakeArray([])},
        {"weights": FakeArray([])},
    )
    assert st_empty == "not_tested"
    assert chk_empty.status == "not_tested"

    chk_inf, st_inf = compare_numerical_results(
        {"weights": FakeArray([math.inf])},
        {"weights": FakeArray([math.inf])},
    )
    assert st_inf == "passed"
    assert any("max_diff=0.000e+00" in ev for ev in chk_inf.evidence)


def test_nested_sequence_reports_actual_max_diff():
    chk, status = compare_numerical_results(
        {"matrix": [[1.0, 2.0], [3.0, 4.0]]},
        {"matrix": [[1.0, 2.0 + 1e-8], [3.0, 4.0]]},
        rel_tol=1e-6,
        abs_tol=1e-9,
    )
    assert status == "passed"
    assert any("max_diff=1.000e-08" in ev for ev in chk.evidence)

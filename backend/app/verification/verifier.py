"""Independent execution and issue-resolution verifier (Owner: Member 4)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from typing import Any

from packaging.utils import canonicalize_name

from app.schemas.dtos import (
    Check,
    CheckStatus,
    Environment,
    Execution,
    Issue,
    Repair,
    ReplaceCellOperation,
    Verification,
)
from app.verification.comparator import compare_numerical_results

_IMPORT_TO_PYPI: dict[str, str] = {
    "sklearn": "scikit-learn",
    "pil": "pillow",
    "cv2": "opencv-python",
    "yaml": "pyyaml",
    "bs4": "beautifulsoup4",
    "bio": "biopython",
    "skimage": "scikit-image",
    "dotenv": "python-dotenv",
    "dateutil": "python-dateutil",
    "imblearn": "imbalanced-learn",
}

_STAGED_PATH_IN_CODE_RE = re.compile(
    r"""(['"])((?:\./)?(?:data/[^'"\s\\]+|requirements\.txt))\1"""
)
_QUOTED_RESOURCE_RE = re.compile(
    r"""'([^']+\.(?:csv|tsv|json|txt|parquet|npy|npz|pkl|pickle|joblib|pt|pth|h5|hdf5|xlsx|xls|db|sqlite))'""",
    re.IGNORECASE,
)
_STAGED_EVIDENCE_RE = re.compile(r"Matching uploaded file staged at '([^']+)'")
_REFERENCED_RESOURCE_RE = re.compile(r"Referenced resource '([^']+)'")
_HARDCODED_PATH_RE = re.compile(r"hardcoded path '([^']+)'", re.IGNORECASE)

_PACKAGE_MSG_RE = re.compile(r"Package '([^']+)'")
_IMPORTED_MOD_RE = re.compile(r"Imported module '([^']+)'")
_TARGET_LACKS_RE = re.compile(r"Target image lacks '([^']+)'")
_NO_MODULE_RE = re.compile(r"No module named '([^']+)'")
_IMPORT_LINE_RE = re.compile(
    r"(?:^|[\s:])(?:from\s+([A-Za-z_][A-Za-z0-9_]*)(?:\.[A-Za-z0-9_.]+)*\s+import\b|import\s+([A-Za-z_][A-Za-z0-9_]*))"
)

_DETERMINISTIC_RELEVANT_CATEGORIES = frozenset(
    {
        "undefined_variable",
        "execution_order",
        "execution_count",
        "hardcoded_path",
        "missing_resource",
        "missing_dependency",
    }
)


def _new_check_id() -> str:
    return str(uuid.uuid4())


def _normalize_pkg(name: str) -> str:
    return canonicalize_name(name.strip())


def _dedupe_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _normalize_resource_candidate(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _match_resource_in_env(candidate: str, resource_hashes: dict[str, str]) -> str | None:
    norm = _normalize_resource_candidate(candidate)
    if norm in resource_hashes:
        return norm
    basename = norm.rsplit("/", 1)[-1]
    if basename == "requirements.txt" and "requirements.txt" in resource_hashes:
        return "requirements.txt"
    staged_data = f"data/{basename}"
    if staged_data in resource_hashes:
        return staged_data
    return None


def _extract_expected_resources(
    issue: Issue, applied_repairs: list[Repair]
) -> list[str]:
    repair_paths: list[str] = []
    for rep in applied_repairs:
        for op in rep.operations:
            if isinstance(op, ReplaceCellOperation):
                for match in _STAGED_PATH_IN_CODE_RE.finditer(op.replacement_source):
                    repair_paths.append(_normalize_resource_candidate(match.group(2)))
    if repair_paths:
        return _dedupe_preserve(repair_paths)

    candidates: list[str] = []
    for ev in issue.evidence:
        for m in _STAGED_EVIDENCE_RE.finditer(ev):
            candidates.append(_normalize_resource_candidate(m.group(1)))
        for m in _REFERENCED_RESOURCE_RE.finditer(ev):
            candidates.append(_normalize_resource_candidate(m.group(1)))
        for m in _QUOTED_RESOURCE_RE.finditer(ev):
            raw = _normalize_resource_candidate(m.group(1))
            if "/" in raw or "\\" in m.group(1):
                base = raw.rsplit("/", 1)[-1]
                candidates.append(
                    "requirements.txt" if base == "requirements.txt" else f"data/{base}"
                )
            else:
                candidates.append(raw)

    for m in _REFERENCED_RESOURCE_RE.finditer(issue.message):
        candidates.append(_normalize_resource_candidate(m.group(1)))
    for m in _HARDCODED_PATH_RE.finditer(issue.message):
        base = _normalize_resource_candidate(m.group(1)).rsplit("/", 1)[-1]
        if base:
            candidates.append(
                "requirements.txt" if base == "requirements.txt" else f"data/{base}"
            )

    return _dedupe_preserve(candidates)


def _extract_expected_packages(issue: Issue) -> list[str]:
    found: list[str] = []
    texts = [issue.message, *issue.evidence]
    for txt in texts:
        for pattern in (_PACKAGE_MSG_RE, _TARGET_LACKS_RE, _IMPORTED_MOD_RE):
            for m in pattern.finditer(txt):
                found.append(m.group(1).strip())
        for m in _NO_MODULE_RE.finditer(txt):
            top = m.group(1).strip().split(".")[0]
            if top:
                found.append(top)
        for m in _IMPORT_LINE_RE.finditer(txt):
            pkg = (m.group(1) or m.group(2) or "").strip()
            if pkg:
                found.append(pkg)
    return _dedupe_preserve(found)


def _package_in_env(pkg_or_mod: str, env_packages: set[str]) -> bool:
    norm = _normalize_pkg(pkg_or_mod)
    if norm in env_packages:
        return True
    mapped = _IMPORT_TO_PYPI.get(pkg_or_mod.strip().lower())
    return bool(mapped and _normalize_pkg(mapped) in env_packages)


def _is_pip_install_issue(issue: Issue) -> bool:
    combined = " ".join([issue.message, *issue.evidence]).lower()
    return "pip install" in combined


def _evaluate_clean_execution(execution: Execution) -> tuple[CheckStatus, Check]:
    """Compute top-level execution_reproducibility and the Clean execution check."""
    evidence = [
        f"Execution '{execution.execution_id}' on version '{execution.version_id}' finished with status '{execution.status}'.",
        f"Code cells completed: {execution.completed_code_cells}/{execution.total_code_cells}.",
        (
            f"Duration: {execution.duration_ms} ms."
            if execution.duration_ms is not None
            else "Duration: N/A."
        ),
    ]
    if execution.environment is not None:
        evidence.append(
            f"Image ID: {execution.environment.image_id} (network_enabled={execution.environment.network_enabled})."
        )
    else:
        evidence.append("Environment manifest unavailable.")

    if execution.failed_cell_id:
        evidence.append(f"Failed cell: '{execution.failed_cell_id}'.")
    if execution.error:
        evidence.append(f"Error: {execution.error}")

    if execution.status == "passed":
        has_failed_cell = any(c.status == "failed" for c in execution.cells)
        has_not_run_cell = any(c.status == "not_run" for c in execution.cells)
        counts_match = execution.completed_code_cells == execution.total_code_cells
        cells_len_mismatch = (
            bool(execution.cells) and len(execution.cells) != execution.total_code_cells
        )
        if has_failed_cell:
            status: CheckStatus = "failed"
            evidence.append(
                "Inconsistent execution evidence: status is 'passed' but at least one cell recorded 'failed'."
            )
        elif not counts_match or has_not_run_cell or cells_len_mismatch:
            status = "not_tested"
            evidence.append(
                "Incomplete execution evidence: recorded cell results do not cover all expected code cells cleanly."
            )
        elif execution.environment is None:
            status = "not_tested"
            evidence.append(
                "Execution cannot be marked reproducible without a recorded environment manifest."
            )
        else:
            status = "passed"
    elif execution.status in ("failed", "timeout"):
        status = "failed"
    else:
        status = "not_tested"

    check = Check(
        check_id=_new_check_id(),
        issue_id=None,
        name="Clean execution",
        status=status,
        evidence=evidence,
    )
    return status, check


def _evaluate_baseline_parity(
    execution: Execution, baseline: Execution
) -> Check:
    """Compare image ID, Python version, network policy, and resource hashes against baseline."""
    if baseline.environment is None or execution.environment is None:
        missing: list[str] = []
        if baseline.environment is None:
            missing.append("baseline")
        if execution.environment is None:
            missing.append("selected execution")
        return Check(
            check_id=_new_check_id(),
            issue_id=None,
            name="Environment & input parity vs. baseline",
            status="not_tested",
            evidence=[
                f"Cannot compare environments: environment manifest unavailable for {', '.join(missing)}."
            ],
        )

    b_env: Environment = baseline.environment
    e_env: Environment = execution.environment
    evidence: list[str] = []

    image_match = b_env.image_id == e_env.image_id
    if image_match:
        evidence.append(f"Image ID matches baseline: {e_env.image_id}.")
    else:
        evidence.append(
            f"Image ID mismatch: baseline='{b_env.image_id}', selected='{e_env.image_id}'."
        )

    python_match = b_env.python_version == e_env.python_version
    if python_match:
        evidence.append(f"Python version matches baseline: {e_env.python_version}.")
    else:
        evidence.append(
            f"Python version mismatch: baseline='{b_env.python_version}', selected='{e_env.python_version}'."
        )

    network_match = b_env.network_enabled == e_env.network_enabled
    if not network_match:
        evidence.append(
            f"Network policy mismatch: baseline={b_env.network_enabled}, selected={e_env.network_enabled}."
        )

    b_res = b_env.resource_hashes
    e_res = e_env.resource_hashes
    resources_match = b_res == e_res
    if resources_match:
        evidence.append(
            f"Resource hashes match baseline ({len(e_res)} resource(s))."
        )
    else:
        added = sorted(set(e_res) - set(b_res))
        removed = sorted(set(b_res) - set(e_res))
        changed = sorted(
            k for k in (set(b_res) & set(e_res)) if b_res[k] != e_res[k]
        )
        if added:
            evidence.append(f"Resources added since baseline: {', '.join(added)}.")
        if removed:
            evidence.append(f"Resources missing vs. baseline: {', '.join(removed)}.")
        if changed:
            evidence.append(f"Resource SHA-256 changed since baseline: {', '.join(changed)}.")

    parity_ok = image_match and python_match and resources_match and network_match
    return Check(
        check_id=_new_check_id(),
        issue_id=None,
        name="Environment & input parity vs. baseline",
        status="passed" if parity_ok else "failed",
        evidence=evidence,
    )


def _is_issue_relevant(
    issue: Issue,
    execution: Execution,
    baseline: Execution | None,
    applied_issue_ids: set[str],
) -> bool:
    if issue.issue_id in applied_issue_ids:
        return True
    if issue.cell_id is not None and execution.failed_cell_id == issue.cell_id:
        return True
    if (
        issue.cell_id is not None
        and baseline is not None
        and baseline.failed_cell_id == issue.cell_id
    ):
        return True
    if issue.status == "confirmed_failure":
        return True
    return issue.category in _DETERMINISTIC_RELEVANT_CATEGORIES


def _evaluate_resource_issue(
    issue: Issue,
    applied_repairs: list[Repair],
    env: Environment,
) -> tuple[CheckStatus, list[str]]:
    expected_resources = _extract_expected_resources(issue, applied_repairs)
    if expected_resources:
        matched: list[str] = []
        missing: list[str] = []
        for candidate in expected_resources:
            key = _match_resource_in_env(candidate, env.resource_hashes)
            if key is not None:
                matched.append(f"{key} ({env.resource_hashes[key][:12]}...)")
            else:
                missing.append(candidate)
        if missing:
            return (
                "failed",
                [
                    f"Cell '{issue.cell_id}' passed, but referenced resource(s) {missing} are absent from execution.environment.resource_hashes."
                ],
            )
        if issue.category == "hardcoded_path" and not applied_repairs:
            return (
                "not_tested",
                [
                    f"Cell '{issue.cell_id}' passed and matching resource(s) {matched} exist, but no applied repair confirms the hardcoded path was replaced."
                ],
            )
        return (
            "passed",
            [
                f"Cell '{issue.cell_id}' passed and referenced resource(s) verified in environment: {', '.join(matched)}."
            ],
        )

    if issue.category == "missing_resource":
        if applied_repairs:
            return (
                "passed",
                [
                    f"Applied repair on cell '{issue.cell_id}' executed cleanly in recorded environment."
                ],
            )
        if not env.resource_hashes:
            return (
                "failed",
                [
                    "No supporting resources are staged in execution.environment.resource_hashes; missing resource remains unresolved."
                ],
            )
        return (
            "not_tested",
            [
                "Cell passed, but specific missing resource path could not be matched against staged resource_hashes without an applied repair."
            ],
        )

    # hardcoded_path without explicit extracted path
    if applied_repairs:
        return (
            "passed",
            [
                f"Applied repair for hardcoded_path on cell '{issue.cell_id}' executed cleanly in recorded environment."
            ],
        )
    return (
        "not_tested",
        [
            f"Hardcoded path issue on cell '{issue.cell_id}' has no applied repair or matched staged resource in environment."
        ],
    )


def _evaluate_dependency_issue(
    issue: Issue,
    applied_repairs: list[Repair],
    env: Environment,
) -> tuple[CheckStatus, list[str]]:
    if _is_pip_install_issue(issue) and not applied_repairs:
        return (
            "not_tested",
            [
                "In-notebook pip install cannot execute in network-isolated sandbox and has no applied repair."
            ],
        )

    if applied_repairs:
        return (
            "passed",
            [
                f"Applied repair for missing_dependency on cell '{issue.cell_id}' passed in recorded environment ({len(env.packages)} packages)."
            ],
        )

    env_packages = {_normalize_pkg(k) for k in env.packages}
    expected_pkgs = _extract_expected_packages(issue)
    if expected_pkgs:
        present = [p for p in expected_pkgs if _package_in_env(p, env_packages)]
        absent = [p for p in expected_pkgs if not _package_in_env(p, env_packages)]
        if absent:
            status: CheckStatus = (
                "failed"
                if (issue.severity == "high" or issue.status == "confirmed_failure")
                else "not_tested"
            )
            return (
                status,
                [
                    f"Cell '{issue.cell_id}' did not fail, but package(s) {absent} remain absent from execution.environment.packages."
                ],
            )
        return (
            "passed",
            [
                f"Cell '{issue.cell_id}' passed and package(s) {present} confirmed in execution.environment.packages."
            ],
        )

    return (
        "not_tested",
        [
            "Dependency issue has no applied repair and no identifiable package name in environment.packages."
        ],
    )


def _evaluate_issue(
    issue: Issue,
    execution: Execution,
    baseline: Execution | None,
    applied_repairs: list[Repair],
    cell_by_id: dict[str, Any],
    clean_status: CheckStatus,
) -> Check:
    was_baseline_failure = (
        baseline is not None
        and baseline.failed_cell_id is not None
        and issue.cell_id == baseline.failed_cell_id
    )
    check_name = (
        f"Previously failing cell ({issue.category})"
        if was_baseline_failure
        else f"Issue verification ({issue.category})"
    )

    if execution.status in ("blocked", "error", "queued", "running"):
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status="not_tested",
            evidence=[
                f"Execution '{execution.execution_id}' has status '{execution.status}'; issue could not be verified."
            ],
        )

    cell_res = cell_by_id.get(issue.cell_id) if issue.cell_id is not None else None
    if issue.cell_id is not None:
        if cell_res is None:
            return Check(
                check_id=_new_check_id(),
                issue_id=issue.issue_id,
                name=check_name,
                status="not_tested",
                evidence=[
                    f"Target cell '{issue.cell_id}' was not recorded in execution '{execution.execution_id}'."
                ],
            )
        if cell_res.status == "failed":
            err_detail = cell_res.error or execution.error or "cell execution failed"
            return Check(
                check_id=_new_check_id(),
                issue_id=issue.issue_id,
                name=check_name,
                status="failed",
                evidence=[
                    f"Cell '{issue.cell_id}' failed during execution '{execution.execution_id}': {err_detail}."
                ],
            )
        if cell_res.status == "not_run":
            return Check(
                check_id=_new_check_id(),
                issue_id=issue.issue_id,
                name=check_name,
                status="not_tested",
                evidence=[
                    f"Cell '{issue.cell_id}' has status 'not_run' (execution stopped before reaching it)."
                ],
            )

    # From here: either issue.cell_id is None (notebook-wide) or cell_res.status == "passed".
    env = execution.environment
    if env is None:
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status="not_tested",
            evidence=[
                "Environment manifest is missing; cannot verify issue resolution."
            ],
        )

    if issue.category in ("hardcoded_path", "missing_resource"):
        status, ev = _evaluate_resource_issue(issue, applied_repairs, env)
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status=status,
            evidence=ev,
        )

    if issue.category == "missing_dependency":
        status, ev = _evaluate_dependency_issue(issue, applied_repairs, env)
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status=status,
            evidence=ev,
        )

    if issue.category in ("undefined_variable", "execution_order"):
        if issue.cell_id is not None:
            return Check(
                check_id=_new_check_id(),
                issue_id=issue.issue_id,
                name=check_name,
                status="passed",
                evidence=[
                    f"Cell '{issue.cell_id}' was reached and passed in top-to-bottom fresh kernel execution."
                ],
            )
        if clean_status == "passed":
            return Check(
                check_id=_new_check_id(),
                issue_id=issue.issue_id,
                name=check_name,
                status="passed",
                evidence=[
                    "All code cells passed in top-to-bottom fresh kernel execution."
                ],
            )
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status="failed" if execution.status in ("failed", "timeout") else "not_tested",
            evidence=[
                f"Notebook-level execution did not complete cleanly (status='{execution.status}')."
            ],
        )

    if issue.category == "execution_count":
        if clean_status == "passed":
            return Check(
                check_id=_new_check_id(),
                issue_id=issue.issue_id,
                name=check_name,
                status="passed",
                evidence=[
                    "Full notebook executed cleanly top-to-bottom in a fresh kernel, resolving out-of-order execution-count concern."
                ],
            )
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status="not_tested",
            evidence=[
                f"Top-to-bottom execution did not complete all cells cleanly ({execution.completed_code_cells}/{execution.total_code_cells})."
            ],
        )

    if issue.category == "randomness":
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status="not_tested",
            evidence=[
                "Single clean execution does not prove stochastic/scientific result equivalence."
            ],
        )

    if issue.category == "external_resource":
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status="not_tested",
            evidence=[
                f"Sandbox executed with network_enabled={env.network_enabled}; external resource availability cannot be verified."
            ],
        )

    if issue.category == "unsupported_syntax":
        combined = " ".join([issue.message, *issue.evidence]).lower()
        is_non_python_magic = "non-python magic" in combined or "%%" in combined
        if not is_non_python_magic and applied_repairs and issue.cell_id is not None:
            return Check(
                check_id=_new_check_id(),
                issue_id=issue.issue_id,
                name=check_name,
                status="passed",
                evidence=[
                    f"Repaired cell '{issue.cell_id}' parsed and passed in fresh Python kernel."
                ],
            )
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status="not_tested",
            evidence=[
                "Unsupported syntax or non-Python cell magic cannot be marked resolved without explicit Python verification."
            ],
        )

    # category == "other"
    if issue.cell_id is not None and (
        applied_repairs or was_baseline_failure or issue.status == "confirmed_failure"
    ):
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status="passed",
            evidence=[
                f"Cell '{issue.cell_id}' executed cleanly in fresh recorded environment."
            ],
        )
    if issue.cell_id is None and applied_repairs and clean_status == "passed":
        return Check(
            check_id=_new_check_id(),
            issue_id=issue.issue_id,
            name=check_name,
            status="passed",
            evidence=[
                "All code cells passed in fresh recorded environment after applied repair."
            ],
        )
    return Check(
        check_id=_new_check_id(),
        issue_id=issue.issue_id,
        name=check_name,
        status="not_tested",
        evidence=[
            "Execution evidence does not independently verify resolution of this issue."
        ],
    )


def _collect_lineage_applied_repairs(
    target_version_id: str, repairs: list[Repair]
) -> dict[str, list[Repair]]:
    """Collect accepted/edited repairs applied along the version lineage ending at target_version_id."""
    applied_repairs = [
        rep
        for rep in repairs
        if rep.applied_version_id is not None
        and rep.decision in ("accepted", "edited")
    ]
    parent_by_applied_version: dict[str, set[str]] = {}
    for rep in applied_repairs:
        assert rep.applied_version_id is not None
        parent_by_applied_version.setdefault(rep.applied_version_id, set()).add(
            rep.version_id
        )

    lineage_applied_versions: set[str] = set()
    frontier: list[str] = [target_version_id]
    visited: set[str] = set()
    while frontier:
        ver_id = frontier.pop()
        if ver_id in visited:
            continue
        visited.add(ver_id)
        parents = parent_by_applied_version.get(ver_id)
        if parents:
            lineage_applied_versions.add(ver_id)
            for parent_id in parents:
                if parent_id not in visited:
                    frontier.append(parent_id)

    by_issue: dict[str, list[Repair]] = {}
    for rep in applied_repairs:
        if rep.applied_version_id in lineage_applied_versions:
            by_issue.setdefault(rep.issue_id, []).append(rep)
    return by_issue


def verify(
    execution: Execution,
    baseline: Execution | None,
    issues: list[Issue],
    repairs: list[Repair],
    analysis_id: str | None = None,
    *,
    baseline_metrics: Mapping[str, Any] | None = None,
    target_metrics: Mapping[str, Any] | None = None,
    rel_tol: float = 1e-6,
    abs_tol: float = 1e-9,
) -> Verification:
    """Independently verify execution reproducibility and issue-resolution evidence."""
    del analysis_id  # Accepted for orchestrator contract parity; persisted by backend repo.

    exec_repro, clean_check = _evaluate_clean_execution(execution)
    checks: list[Check] = [clean_check]

    if baseline is not None:
        checks.append(_evaluate_baseline_parity(execution, baseline))

    applied_repairs_by_issue = _collect_lineage_applied_repairs(
        execution.version_id, repairs
    )

    applied_issue_ids = set(applied_repairs_by_issue.keys())
    cell_by_id = {c.cell_id: c for c in execution.cells}

    for issue in issues:
        if not _is_issue_relevant(issue, execution, baseline, applied_issue_ids):
            continue
        checks.append(
            _evaluate_issue(
                issue=issue,
                execution=execution,
                baseline=baseline,
                applied_repairs=applied_repairs_by_issue.get(issue.issue_id, []),
                cell_by_id=cell_by_id,
                clean_status=exec_repro,
            )
        )

    sci_repro: CheckStatus = "not_tested"
    if baseline_metrics is not None or target_metrics is not None:
        comp_check, comp_status = compare_numerical_results(
            baseline_metrics,
            target_metrics,
            rel_tol=rel_tol,
            abs_tol=abs_tol,
        )
        if exec_repro != "passed" and comp_status == "passed":
            comp_status = "not_tested"
            comp_check = comp_check.model_copy(
                update={
                    "status": "not_tested",
                    "evidence": list(comp_check.evidence)
                    + [
                        f"Scientific result reproducibility downgraded to 'not_tested' because execution_reproducibility is '{exec_repro}'."
                    ],
                }
            )
        checks.append(comp_check)
        sci_repro = comp_status

    return Verification(
        version_id=execution.version_id,
        execution_id=execution.execution_id,
        baseline_execution_id=baseline.execution_id if baseline is not None else None,
        execution_reproducibility=exec_repro,
        scientific_result_reproducibility=sci_repro,
        checks=checks,
    )

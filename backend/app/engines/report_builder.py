"""Evidence-based report builder, Jinja2 HTML renderer, and ZIP packager (Owner: Member 2)."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.schemas.dtos import (
    Analysis,
    Execution,
    Issue,
    Notebook,
    Repair,
    Report,
    Verification,
)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def _derive_issue_status_for_report(
    issue: Issue,
    execution: Execution,
    verification: Verification,
) -> Issue:
    """Derive current issue status against selected verification without mutating history."""
    matching_checks = [c for c in verification.checks if c.issue_id == issue.issue_id]
    new_status = issue.status

    if matching_checks:
        statuses = {c.status for c in matching_checks}
        if "failed" in statuses:
            new_status = "confirmed_failure"
        elif statuses == {"passed"}:
            new_status = "resolved"
        elif "not_tested" in statuses:
            new_status = "not_tested"
    elif (
        execution.status in ("failed", "timeout")
        and execution.failed_cell_id is not None
        and issue.cell_id == execution.failed_cell_id
    ):
        new_status = "confirmed_failure"
    elif execution.status in ("blocked", "error") and issue.status == "potential":
        new_status = "not_tested"

    if new_status == issue.status:
        return issue
    return issue.model_copy(update={"status": new_status})


def _build_limitations(
    analysis: Analysis,
    baseline: Execution | None,
    execution: Execution,
    verification: Verification,
) -> list[str]:
    limitations: list[str] = [
        "Execution reproducibility verifies clean top-to-bottom execution in the recorded sandbox environment, not scientific correctness or numerical equivalence.",
        f"Scientific result reproducibility status: {verification.scientific_result_reproducibility}.",
    ]
    if baseline is None:
        limitations.append(
            "Baseline execution on the original notebook version was not run (not tested)."
        )
    if analysis.ai_status != "completed":
        limitations.append(
            f"External AI analysis status was '{analysis.ai_status}'; deterministic checks and execution evidence remain authoritative."
        )
    if execution.status in ("blocked", "error"):
        limitations.append(
            f"Sandbox execution ended with status '{execution.status}'; execution reproducibility could not be established."
        )
    if execution.environment is not None and not execution.environment.network_enabled:
        limitations.append(
            "Sandbox executed with network access disabled; external downloads or API calls cannot succeed."
        )
    if execution.environment is None:
        limitations.append(
            "Environment manifest could not be collected for this execution."
        )
    return limitations


def _build_deterministic_summary(
    notebook: Notebook,
    baseline: Execution | None,
    execution: Execution,
    verification: Verification,
    issues: list[Issue],
    repairs: list[Repair],
) -> str:
    parts: list[str] = [
        f"Notebook '{notebook.filename}' (version {execution.version_id}) executed with status '{execution.status}' "
        f"({execution.completed_code_cells}/{execution.total_code_cells} code cells completed)."
    ]
    if baseline is not None:
        parts.append(
            f"Original baseline execution status was '{baseline.status}' "
            f"({baseline.completed_code_cells}/{baseline.total_code_cells} code cells completed)."
        )
    else:
        parts.append("Original baseline execution was not tested.")

    resolved_count = sum(1 for i in issues if i.status == "resolved")
    unresolved_count = sum(
        1 for i in issues if i.status in ("confirmed_failure", "unresolved", "potential")
    )
    accepted_count = sum(1 for r in repairs if r.decision in ("accepted", "edited"))
    parts.append(
        f"Verification execution reproducibility: {verification.execution_reproducibility}; "
        f"scientific result reproducibility: {verification.scientific_result_reproducibility}. "
        f"Issues: {len(issues)} total ({resolved_count} resolved, {unresolved_count} remaining). "
        f"Repairs approved/edited: {accepted_count}/{len(repairs)}."
    )
    return " ".join(parts)


def build_report(
    notebook: Notebook,
    analysis: Analysis,
    execution: Execution,
    verification: Verification,
    *,
    baseline: Execution | None = None,
    issues: list[Issue] | None = None,
    repairs: list[Repair] | None = None,
    summary: str | None = None,
) -> Report:
    """Assemble Report DTO strictly from persisted analysis, execution, and verification evidence."""
    raw_issues = list(issues or [])
    derived_issues = [
        _derive_issue_status_for_report(iss, execution, verification)
        for iss in raw_issues
    ]
    repair_list = list(repairs or [])
    limitations = _build_limitations(analysis, baseline, execution, verification)
    final_summary = (
        summary.strip()
        if summary and summary.strip()
        else _build_deterministic_summary(
            notebook, baseline, execution, verification, derived_issues, repair_list
        )
    )

    return Report(
        notebook_id=notebook.notebook_id,
        version_id=execution.version_id,
        analysis_id=analysis.analysis_id,
        baseline=baseline,
        execution=execution,
        verification=verification,
        issues=derived_issues,
        repairs=repair_list,
        limitations=limitations,
        summary=final_summary,
        artifacts=["notebook", "report", "package"],
    )


def render_report_html(report: Report) -> str:
    """Render Report DTO to HTML with Jinja2 autoescape enabled."""
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("report.html.j2")
    return template.render(report=report)


def format_tested_requirements(execution: Execution) -> str:
    """Format tested sandbox package inventory (never claimed as original author's env)."""
    header = [
        "# Tested sandbox environment packages (NOT recovered original author environment)",
    ]
    if execution.environment is None:
        header.append("# Environment manifest unavailable.")
        return "\n".join(header) + "\n"
    header.append(f"# Image: {execution.environment.image_id}")
    header.append(f"# Python: {execution.environment.python_version}")
    lines = header + [
        f"{pkg}=={ver}"
        for pkg, ver in sorted(execution.environment.packages.items())
    ]
    return "\n".join(lines) + "\n"


def build_report_package_zip(
    *,
    notebook_filename: str,
    version_notebook_bytes: bytes,
    report: Report,
    report_html: str,
    logs_bytes: bytes | None = None,
) -> bytes:
    """Package selected version, report, environment, and logs into a ZIP (no raw datasets)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"notebook/{notebook_filename}", version_notebook_bytes)
        zf.writestr("report/report.html", report_html.encode("utf-8"))
        zf.writestr("report/report.json", report.model_dump_json(indent=2).encode("utf-8"))
        zf.writestr(
            "environment/requirements_tested.txt",
            format_tested_requirements(report.execution).encode("utf-8"),
        )
        if report.execution.environment is not None:
            zf.writestr(
                "environment/environment.json",
                report.execution.environment.model_dump_json(indent=2).encode("utf-8"),
            )
        else:
            zf.writestr(
                "environment/environment.json",
                json.dumps({"environment": None}, indent=2).encode("utf-8"),
            )
        if logs_bytes is not None:
            zf.writestr("logs/execution_logs.json", logs_bytes)
    return buf.getvalue()

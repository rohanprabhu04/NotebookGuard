"""Public internal interface for the AI engine (Owner: Member 3)."""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

from app.ai_engine.client import AgnesClient, AgnesClientError, AgnesConfig
from app.ai_engine.context_builder import prepare_context, sanitize_untrusted_text
from app.ai_engine.prompts import (
    PROMPT_VERSION,
    build_analysis_messages,
    build_formatting_retry_messages,
    build_summary_messages,
)
from app.ai_engine.validator import validate_model_response
from app.schemas.dtos import AIContext, AIResult, AIUsage

_MAX_CACHE_ENTRIES = 64
_RESPONSE_CACHE: OrderedDict[tuple[str, ...], AIResult] = OrderedDict()


def clear_cache() -> None:
    """Clear the optional in-memory AI response cache."""
    _RESPONSE_CACHE.clear()


def _merge_usage(first: AIUsage, second: AIUsage) -> AIUsage:
    in_tok = (
        (first.input_tokens or 0) + (second.input_tokens or 0)
        if first.input_tokens is not None or second.input_tokens is not None
        else None
    )
    out_tok = (
        (first.output_tokens or 0) + (second.output_tokens or 0)
        if first.output_tokens is not None or second.output_tokens is not None
        else None
    )
    return AIUsage(
        model=second.model,
        latency_ms=first.latency_ms + second.latency_ms,
        input_tokens=in_tok,
        output_tokens=out_tok,
        request_count=first.request_count + second.request_count,
    )


def _run_analysis(
    context: AIContext,
    *,
    failure_mode: bool,
    client: AgnesClient | None = None,
    use_cache: bool = True,
) -> AIResult:
    if not context.allow_ai:
        return AIResult(
            status="skipped",
            summary=None,
            proposals=[],
            warnings=["AI analysis skipped because user consent (allow_ai) is false."],
            usage=None,
        )

    active_client = client or AgnesClient(AgnesConfig.from_env())
    if not active_client.config.is_configured:
        return AIResult(
            status="unavailable",
            summary=None,
            proposals=[],
            warnings=["Agnes AI is not configured (missing AGNES_API_KEY, model, or base URL)."],
            usage=None,
        )

    prepared = prepare_context(context)
    if prepared.blocked_for_sensitive_data:
        return AIResult(
            status="skipped",
            summary=None,
            proposals=[],
            warnings=prepared.warnings,
            usage=None,
        )

    cache_key = (
        context.notebook_id,
        context.version_id,
        prepared.context_sha256,
        active_client.config.model,
        PROMPT_VERSION,
        "failure" if failure_mode else "initial",
    )
    if use_cache and cache_key in _RESPONSE_CACHE:
        _RESPONSE_CACHE.move_to_end(cache_key)
        return _RESPONSE_CACHE[cache_key]

    warnings = list(prepared.warnings)
    messages = build_analysis_messages(prepared, failure_mode=failure_mode)

    try:
        resp1 = active_client.chat_completion(messages, json_mode=True)
    except AgnesClientError as exc:
        warnings.append(exc.message)
        return AIResult(
            status="unavailable",
            summary=None,
            proposals=[],
            warnings=warnings,
            usage=exc.usage,
        )

    cumulative_usage = resp1.usage
    outcome = validate_model_response(resp1.content, context)

    # One bounded formatting retry on malformed JSON / invalid schema
    if not outcome.valid_structure:
        retry_messages = build_formatting_retry_messages(
            messages,
            resp1.content,
            outcome.error_reason or "invalid response format",
        )
        try:
            resp2 = active_client.chat_completion(retry_messages, json_mode=True)
            cumulative_usage = _merge_usage(cumulative_usage, resp2.usage)
            outcome = validate_model_response(resp2.content, context)
        except AgnesClientError as exc:
            if exc.usage is not None:
                cumulative_usage = _merge_usage(cumulative_usage, exc.usage)
            warnings.extend(outcome.warnings)
            warnings.append(f"Formatting retry failed: {exc.message}")
            return AIResult(
                status="invalid_response",
                summary=None,
                proposals=[],
                warnings=warnings,
                usage=cumulative_usage,
            )

    warnings.extend(outcome.warnings)
    if not outcome.valid_structure:
        return AIResult(
            status="invalid_response",
            summary=None,
            proposals=[],
            warnings=warnings,
            usage=cumulative_usage,
        )

    result = AIResult(
        status="completed",
        summary=outcome.summary,
        proposals=outcome.proposals,
        warnings=warnings,
        usage=cumulative_usage,
    )

    if use_cache:
        _RESPONSE_CACHE[cache_key] = result
        _RESPONSE_CACHE.move_to_end(cache_key)
        while len(_RESPONSE_CACHE) > _MAX_CACHE_ENTRIES:
            _RESPONSE_CACHE.popitem(last=False)

    return result


def analyze(
    context: AIContext,
    *,
    client: AgnesClient | None = None,
    use_cache: bool = True,
) -> AIResult:
    """Analyze notebook context and return validated proposals (no DB/file writes)."""
    return _run_analysis(context, failure_mode=False, client=client, use_cache=use_cache)


def analyze_failure(
    context: AIContext,
    *,
    client: AgnesClient | None = None,
    use_cache: bool = True,
) -> AIResult:
    """Analyze a failed execution and return validated repair proposals."""
    return _run_analysis(context, failure_mode=True, client=client, use_cache=use_cache)


def _deterministic_summary(report_facts: dict[str, Any]) -> str:
    exec_info = report_facts.get("execution") or {}
    ver_info = report_facts.get("verification") or {}
    issues = report_facts.get("issues") or []
    repairs = report_facts.get("repairs") or []

    exec_status = exec_info.get("status", "unknown")
    completed = exec_info.get("completed_code_cells", 0)
    total = exec_info.get("total_code_cells", 0)
    exec_repro = ver_info.get("execution_reproducibility", "not_tested")
    sci_repro = ver_info.get("scientific_result_reproducibility", "not_tested")
    baseline_present = report_facts.get("baseline") is not None

    return (
        f"Execution status: {exec_status} ({completed}/{total} code cells completed). "
        f"Execution reproducibility: {exec_repro}; scientific result reproducibility: {sci_repro}. "
        f"Baseline comparison: {'present' if baseline_present else 'not tested'}. "
        f"Recorded {len(issues)} issue(s) and {len(repairs)} repair decision(s)."
    )


def summarize(
    report_facts: dict[str, Any],
    *,
    client: AgnesClient | None = None,
) -> str:
    """Optional report summary generated strictly from verified report facts."""
    fallback = _deterministic_summary(report_facts)
    if not report_facts.get("allow_ai", False):
        return fallback

    active_client = client or AgnesClient(AgnesConfig.from_env())
    if not active_client.config.is_configured:
        return fallback

    # Sanitize string fields inside report_facts before sending
    safe_facts: dict[str, Any] = {}
    for k, v in report_facts.items():
        if isinstance(v, str):
            cleaned, _, blocked = sanitize_untrusted_text(v)
            if blocked:
                return fallback
            safe_facts[k] = cleaned
        else:
            safe_facts[k] = v

    try:
        resp = active_client.chat_completion(
            build_summary_messages(safe_facts),
            json_mode=False,
            temperature=0.1,
        )
        text = resp.content.strip()
        return text if text else fallback
    except AgnesClientError:
        return fallback

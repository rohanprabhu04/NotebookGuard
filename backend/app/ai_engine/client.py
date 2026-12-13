"""Agnes HTTP client with timeouts, retries, and sanitized logging (Owner: Member 3)."""

from __future__ import annotations

import logging
import os
import random
import time
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from app.schemas.dtos import AIUsage

logger = logging.getLogger(__name__)

DEFAULT_AGNES_BASE_URL = "https://apihub.agnes-ai.com/v1"
DEFAULT_AGNES_MODEL = "agnes-3.0-flash"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_RETRIES = 2
MAX_RETRY_AFTER_SECONDS = 15.0

_NON_RETRYABLE_STATUS_CODES = frozenset({400, 401, 403, 404, 422})


def _load_dotenv_if_available() -> None:
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv()
    except ImportError:
        pass


@dataclass(frozen=True)
class AgnesConfig:
    api_key: str
    model: str = DEFAULT_AGNES_MODEL
    base_url: str = DEFAULT_AGNES_BASE_URL
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_retries: int = DEFAULT_MAX_RETRIES
    base_backoff_seconds: float = 0.75

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key.strip() and self.model.strip() and self.base_url.strip())

    @classmethod
    def from_env(cls) -> "AgnesConfig":
        _load_dotenv_if_available()
        return cls(
            api_key=os.getenv("AGNES_API_KEY", "").strip(),
            model=os.getenv("AGNES_MODEL", "").strip() or DEFAULT_AGNES_MODEL,
            base_url=(os.getenv("AGNES_API_BASE_URL", "").strip() or DEFAULT_AGNES_BASE_URL).rstrip("/"),
            timeout_seconds=float(os.getenv("AGNES_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS))),
            max_retries=int(os.getenv("AGNES_MAX_RETRIES", str(DEFAULT_MAX_RETRIES))),
        )


@dataclass(frozen=True)
class AgnesCompletionResponse:
    content: str
    usage: AIUsage


class AgnesClientError(Exception):
    """Sanitized exception raised when Agnes cannot complete a request."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int | None = None,
        usage: AIUsage | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.usage = usage


def _parse_retry_after(header_val: str | None) -> float | None:
    if not header_val:
        return None
    try:
        seconds = float(header_val.strip())
    except ValueError:
        return None
    if seconds < 0:
        return None
    return min(seconds, MAX_RETRY_AFTER_SECONDS)


def _compute_backoff(attempt: int, base_backoff: float, retry_after: float | None) -> float:
    if retry_after is not None:
        return retry_after
    jitter = random.uniform(0.0, 0.25)
    return min(MAX_RETRY_AFTER_SECONDS, base_backoff * (2**attempt) + jitter)


class AgnesClient:
    """HTTPX client for Agnes Chat Completions API with bounded retries."""

    def __init__(
        self,
        config: AgnesConfig | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config or AgnesConfig.from_env()
        self._transport = transport
        self._sleep = sleep_fn

    def chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = True,
        temperature: float = 0.1,
    ) -> AgnesCompletionResponse:
        if not self.config.is_configured:
            raise AgnesClientError(
                code="AI_NOT_CONFIGURED",
                message="Agnes API key or configuration is missing.",
            )

        url = f"{self.config.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        attempts_allowed = 1 + max(0, self.config.max_retries)
        request_count = 0
        total_input_tokens: int | None = None
        total_output_tokens: int | None = None
        start_ns = time.monotonic_ns()
        last_error: AgnesClientError | None = None

        with httpx.Client(
            timeout=httpx.Timeout(self.config.timeout_seconds),
            transport=self._transport,
        ) as client:
            for attempt in range(attempts_allowed):
                request_count += 1
                try:
                    resp = client.post(url, headers=headers, json=payload)
                except httpx.TimeoutException:
                    last_error = AgnesClientError(
                        code="AI_TIMEOUT",
                        message=f"Agnes request timed out after {self.config.timeout_seconds}s.",
                    )
                    self._log_attempt("timeout", None, attempt, start_ns, request_count)
                    if attempt < attempts_allowed - 1:
                        self._sleep(_compute_backoff(attempt, self.config.base_backoff_seconds, None))
                        continue
                    break
                except httpx.TransportError as exc:
                    last_error = AgnesClientError(
                        code="AI_NETWORK_ERROR",
                        message=f"Network error contacting Agnes: {type(exc).__name__}",
                    )
                    self._log_attempt("transport_error", None, attempt, start_ns, request_count)
                    if attempt < attempts_allowed - 1:
                        self._sleep(_compute_backoff(attempt, self.config.base_backoff_seconds, None))
                        continue
                    break

                if resp.status_code == 200:
                    elapsed_ms = max(0, (time.monotonic_ns() - start_ns) // 1_000_000)
                    content, in_tok, out_tok = self._extract_completion(resp)
                    total_input_tokens = in_tok
                    total_output_tokens = out_tok
                    usage = AIUsage(
                        model=self.config.model,
                        latency_ms=elapsed_ms,
                        input_tokens=total_input_tokens,
                        output_tokens=total_output_tokens,
                        request_count=request_count,
                    )
                    logger.info(
                        "agnes_request status=ok model=%s latency_ms=%d requests=%d in_tokens=%s out_tokens=%s",
                        self.config.model,
                        elapsed_ms,
                        request_count,
                        total_input_tokens,
                        total_output_tokens,
                    )
                    return AgnesCompletionResponse(content=content, usage=usage)

                status = resp.status_code
                if status in _NON_RETRYABLE_STATUS_CODES:
                    self._log_attempt("auth_or_client_error", status, attempt, start_ns, request_count)
                    elapsed_ms = max(0, (time.monotonic_ns() - start_ns) // 1_000_000)
                    raise AgnesClientError(
                        code=f"AI_HTTP_{status}",
                        message=f"Agnes rejected request with HTTP {status} (not retried).",
                        status_code=status,
                        usage=AIUsage(
                            model=self.config.model,
                            latency_ms=elapsed_ms,
                            input_tokens=None,
                            output_tokens=None,
                            request_count=request_count,
                        ),
                    )

                retryable = status == 429 or 500 <= status < 600
                last_error = AgnesClientError(
                    code=f"AI_HTTP_{status}",
                    message=f"Agnes returned HTTP {status}.",
                    status_code=status,
                )
                self._log_attempt("http_error", status, attempt, start_ns, request_count)
                if retryable and attempt < attempts_allowed - 1:
                    retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
                    self._sleep(
                        _compute_backoff(attempt, self.config.base_backoff_seconds, retry_after)
                    )
                    continue
                break

        elapsed_ms = max(0, (time.monotonic_ns() - start_ns) // 1_000_000)
        usage = AIUsage(
            model=self.config.model,
            latency_ms=elapsed_ms,
            input_tokens=total_input_tokens,
            output_tokens=total_output_tokens,
            request_count=request_count,
        )
        assert last_error is not None
        raise AgnesClientError(
            code=last_error.code,
            message=last_error.message,
            status_code=last_error.status_code,
            usage=usage,
        )

    def _extract_completion(self, resp: httpx.Response) -> tuple[str, int | None, int | None]:
        try:
            body = resp.json()
        except ValueError as exc:
            raise AgnesClientError(
                code="AI_INVALID_HTTP_BODY",
                message="Agnes returned non-JSON HTTP response body.",
                status_code=resp.status_code,
            ) from exc

        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AgnesClientError(
                code="AI_INVALID_HTTP_BODY",
                message="Agnes response missing choices.",
                status_code=resp.status_code,
            )

        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise AgnesClientError(
                code="AI_INVALID_HTTP_BODY",
                message="Agnes response missing assistant content string.",
                status_code=resp.status_code,
            )

        usage_raw = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        in_tok = usage_raw.get("prompt_tokens")
        out_tok = usage_raw.get("completion_tokens")
        return (
            content,
            in_tok if isinstance(in_tok, int) else None,
            out_tok if isinstance(out_tok, int) else None,
        )

    def _log_attempt(
        self,
        outcome: str,
        status_code: int | None,
        attempt: int,
        start_ns: int,
        request_count: int,
    ) -> None:
        elapsed_ms = max(0, (time.monotonic_ns() - start_ns) // 1_000_000)
        logger.warning(
            "agnes_request status=%s http_status=%s model=%s attempt=%d requests=%d elapsed_ms=%d",
            outcome,
            status_code,
            self.config.model,
            attempt + 1,
            request_count,
            elapsed_ms,
        )

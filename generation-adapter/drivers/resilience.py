#!/usr/bin/env python3
"""Adaptive Backoff & Retry Policy for Cloud Video API calls (v3.8.0)."""

import logging
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional, Tuple, TypeVar

import requests

T = TypeVar("T")

DEFAULT_RETRYABLE_STATUSES: Tuple[int, ...] = (429, 500, 502, 503, 504)
NON_RETRYABLE_STATUSES: Tuple[int, ...] = (400, 401, 403, 404)

_LOG = logging.getLogger(__name__)


def _parse_retry_after(raw_value: Any) -> Optional[float]:
    """Parse a numeric Retry-After header value in seconds, or return None."""
    if raw_value is None:
        return None
    try:
        val = float(str(raw_value).strip())
        if val >= 0:
            return val
    except (TypeError, ValueError):
        return None
    return None


def _get_retry_after_header(headers: Any) -> Any:
    """Case-insensitive lookup for Retry-After header."""
    if headers is None or not hasattr(headers, "get"):
        return None
    val = headers.get("Retry-After")
    if val is None:
        val = headers.get("retry-after")
    return val


@dataclass(frozen=True)
class RetryPolicy:
    """Configuration for adaptive exponential backoff and Retry-After handling."""

    max_attempts: int = 3
    base_delay_sec: float = 1.0
    max_delay_sec: float = 30.0
    backoff_factor: float = 2.0
    retryable_statuses: Tuple[int, ...] = DEFAULT_RETRYABLE_STATUSES
    non_retryable_statuses: Tuple[int, ...] = NON_RETRYABLE_STATUSES

    def compute_delay(self, attempt: int, retry_after: Any = None) -> float:
        """Compute sleep duration (seconds), prioritizing Retry-After up to max_delay_sec."""
        parsed_ra = _parse_retry_after(retry_after)
        if parsed_ra is not None:
            return min(float(self.max_delay_sec), max(0.0, parsed_ra))
        exp = float(self.base_delay_sec) * (float(self.backoff_factor) ** max(0, attempt - 1))
        return min(float(self.max_delay_sec), max(0.0, exp))


def execute_with_retry(
    fn: Callable[[], T],
    policy: Optional[RetryPolicy] = None,
    sleep_fn: Callable[[float], Any] = time.sleep,
    logger: Optional[logging.Logger] = None,
) -> T:
    """Execute ``fn`` with exponential backoff, Retry-After support, and 4xx fail-fast."""
    active_policy = policy or RetryPolicy()
    attempts = max(1, int(active_policy.max_attempts))
    log = logger or _LOG

    for attempt in range(1, attempts + 1):
        try:
            result = fn()
        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
            TimeoutError,
            ConnectionError,
        ) as exc:
            if attempt >= attempts:
                raise
            delay = active_policy.compute_delay(attempt)
            log.warning(
                "Transient network error on attempt %d/%d (%s); retrying in %.2fs",
                attempt,
                attempts,
                exc,
                delay,
            )
            if delay > 0:
                sleep_fn(delay)
            continue
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code is None:
                resp = getattr(exc, "response", None)
                status_code = getattr(resp, "status_code", None)
            if (
                status_code in active_policy.non_retryable_statuses
                or status_code not in active_policy.retryable_statuses
                or attempt >= attempts
            ):
                raise
            headers = getattr(getattr(exc, "response", None), "headers", None)
            retry_after = _get_retry_after_header(headers)
            delay = active_policy.compute_delay(attempt, retry_after)
            log.warning(
                "Retryable HTTP %s on attempt %d/%d; retrying in %.2fs",
                status_code,
                attempt,
                attempts,
                delay,
            )
            if delay > 0:
                sleep_fn(delay)
            continue

        status_code = getattr(result, "status_code", None)
        if status_code is None:
            return result
        if status_code in active_policy.non_retryable_statuses:
            return result
        if status_code in active_policy.retryable_statuses and attempt < attempts:
            retry_after = _get_retry_after_header(getattr(result, "headers", None))
            delay = active_policy.compute_delay(attempt, retry_after)
            log.warning(
                "Retryable HTTP %s on attempt %d/%d%s; retrying in %.2fs",
                status_code,
                attempt,
                attempts,
                f" (Retry-After={retry_after})" if retry_after is not None else "",
                delay,
            )
            if delay > 0:
                sleep_fn(delay)
            continue
        return result

    raise RuntimeError("execute_with_retry exhausted attempts unexpectedly")

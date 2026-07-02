"""Retry policy for the notification delivery engine."""

from __future__ import annotations

#: Maximum number of automatic retries per delivery attempt.
RETRY_MAX_ATTEMPTS: int = 5
#: Base delay (seconds) for the first retry; doubles each step, capped at :data:`RETRY_MAX_DELAY`.
RETRY_BASE_DELAY: int = 1
#: Cap on the exponential backoff schedule (seconds).
RETRY_MAX_DELAY: int = 300

#: Retryable Firebase error codes (UNAVAILABLE, DEADLINE_EXCEEDED, INTERNAL, RESOURCE_EXHAUSTED, ABORTED).
_RETRYABLE_CODES: frozenset[str] = frozenset(
    {"UNAVAILABLE", "DEADLINE_EXCEEDED", "INTERNAL", "RESOURCE_EXHAUSTED", "ABORTED"}
)
#: Permanent invalid-token codes (NOT_FOUND, INVALID_ARGUMENT).
_PERMANENT_INVALID_TOKEN_CODES: frozenset[str] = frozenset({"NOT_FOUND", "INVALID_ARGUMENT"})
#: Permanent config / auth codes (PERMISSION_DENIED, UNAUTHENTICATED).
_PERMANENT_CONFIG_CODES: frozenset[str] = frozenset({"PERMISSION_DENIED", "UNAUTHENTICATED"})


def _coerce_code(value: object) -> str | None:
    """Return the Firebase error code from value (str, exc, or None)."""
    if value is None:
        return None
    if isinstance(value, str):
        return value or None
    code = getattr(value, "code", None)
    if isinstance(code, str) and code:
        return code
    return None


class RetryPolicy:

    def max_retries(self) -> int:
        return RETRY_MAX_ATTEMPTS

    def retry_delay(self, attempt: int) -> int:
        if not isinstance(attempt, int) or isinstance(attempt, bool):
            raise TypeError(f"attempt must be an int, got {type(attempt).__name__}")
        if attempt < 0:
            return RETRY_BASE_DELAY
        delay = RETRY_BASE_DELAY * (2**attempt)
        return min(delay, RETRY_MAX_DELAY)

    def should_retry(self, code_or_exception: object) -> bool:
        code = _coerce_code(code_or_exception)
        return code is not None and code in _RETRYABLE_CODES

    def is_invalid_token(self, code_or_exception: object) -> bool:
        code = _coerce_code(code_or_exception)
        return code is not None and code in _PERMANENT_INVALID_TOKEN_CODES

    def is_config_error(self, code_or_exception: object) -> bool:
        code = _coerce_code(code_or_exception)
        return code is not None and code in _PERMANENT_CONFIG_CODES

    def classify(self, code_or_exception: object) -> str:
        if self.should_retry(code_or_exception):
            return "retry"
        if self.is_invalid_token(code_or_exception):
            return "invalid_token"
        if self.is_config_error(code_or_exception):
            return "config"
        return "permanent"


__all__ = [
    "RETRY_BASE_DELAY",
    "RETRY_MAX_ATTEMPTS",
    "RETRY_MAX_DELAY",
    "RetryPolicy",
]

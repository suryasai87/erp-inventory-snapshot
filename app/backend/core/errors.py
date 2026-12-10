"""Typed application errors → ``{"error": {"code": str, "message": str}}`` with the right HTTP status.

Writes check in this order so a client always sees the most fundamental problem first:
400 ``ValidationFailed`` → 503 ``StoreUnavailable`` (store down, app schema not provisioned, kiosk mode)
→ 403 ``Forbidden`` → 409 ``Conflict``. Reads never raise these for data problems (they degrade to the next tier);
only 400 for malformed parameters, 403 on admin-only views and 404 for an unknown request id.
"""
from __future__ import annotations

from typing import Any


class AppError(Exception):
    status: int = 500
    code: str = "error"

    def __init__(self, message: str, code: str | None = None, *, extra: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.extra: dict[str, Any] = dict(extra or {})

    def body(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, **self.extra}}


class ValidationFailed(AppError):
    status = 400
    code = "validation"


class StoreUnavailable(AppError):
    status = 503
    code = "store_unavailable"


class Forbidden(AppError):
    status = 403
    code = "forbidden"


class NotFound(AppError):
    status = 404
    code = "not_found"


class Conflict(AppError):
    status = 409
    code = "conflict"


# SQLSTATEs meaning "reachable but not provisioned for us" — the setup job fixes them (never an outage).
NOT_PROVISIONED_SQLSTATES = {"42P01", "42501", "3F000", "3D000", "42703", "42883"}
RETRYABLE_SQLSTATES = {"40001", "40P01", "55P03"}


def sqlstate_of(exc: BaseException) -> str | None:
    state = getattr(exc, "sqlstate", None)
    if state:
        return str(state)
    diag = getattr(exc, "diag", None)
    return getattr(diag, "sqlstate", None) if diag is not None else None


def classify_store_error(exc: BaseException, what: str = "Lakebase") -> AppError:
    """Map a psycopg / pool exception raised during a governed write to the right typed error."""
    if isinstance(exc, AppError):
        return exc
    state = sqlstate_of(exc)
    msg = f"{type(exc).__name__}: {' '.join(str(exc).split())[:240]}"
    if state in NOT_PROVISIONED_SQLSTATES:
        return StoreUnavailable(f"{what} app schema is not provisioned for the app ({state}) — run the setup job. {msg}",
                                code="not_provisioned")
    if state == "23505":
        return Conflict(f"duplicate record: {msg}", code="duplicate")
    if state in RETRYABLE_SQLSTATES:
        return Conflict(f"concurrent update, please retry: {msg}", code="retry")
    if state == "57014":
        return StoreUnavailable(f"{what} statement timed out: {msg}", code="timeout")
    if state and state.startswith("23"):
        return ValidationFailed(f"record rejected by a constraint: {msg}", code="constraint")
    return StoreUnavailable(f"{what} unavailable: {msg}")

"""Router helpers: the never-5xx read wrapper and strict query-parameter parsing (malformed input → 400)."""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Callable, Iterable

from backend.core import reader
from backend.core.errors import AppError, ValidationFailed
from backend.core.reader import Tier, ViewUnavailable

log = logging.getLogger("erpinv.api")


def safe_view(name: str, view: Callable[[Tier], dict], empty: Callable[[], dict], key: tuple = (),
              cache: bool = True) -> dict[str, Any]:
    """Run a view through the tiers and attach ``source``. If no tier (not even the snapshot) can compute it, answer
    a contract-shaped empty payload. 4xx errors propagate; a read never answers 5xx."""
    try:
        data, src = reader.run(name, view, key=key, cache=cache)
    except ViewUnavailable as exc:
        data, src = empty(), reader.empty_source(exc.reasons)
    except AppError as exc:
        if exc.status < 500:
            raise
        data, src = empty(), reader.empty_source(exc.message)
    except Exception as exc:  # noqa: BLE001
        log.exception("read view %s failed", name)
        data, src = empty(), reader.empty_source(f"{type(exc).__name__}: {str(exc)[:160]}")
    return {**data, "source": src}


def parse_date(value: str | None, name: str = "date") -> str | None:
    if value is None or value == "":
        return None
    try:
        return dt.date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        raise ValidationFailed(f"{name} must be a date YYYY-MM-DD", code=f"invalid_{name}") from None


def parse_multi(value: str | None, allowed: Iterable[str], name: str) -> list[str]:
    """Comma-separated multi-value filter; every value must be one of ``allowed`` (400 otherwise)."""
    if value is None or not value.strip():
        return []
    allowed_set = list(allowed)
    out: list[str] = []
    for part in value.split(","):
        v = part.strip()
        if not v:
            continue
        if v not in allowed_set:
            raise ValidationFailed(f"{name} must be one or more of {', '.join(allowed_set)} (got {v!r})",
                                   code=f"invalid_{name}")
        if v not in out:
            out.append(v)
    return out


def parse_page(page: int | None, page_size: int | None, default_size: int = 50, max_size: int = 500) -> tuple[int, int]:
    p = 1 if page is None else int(page)
    if p < 1:
        raise ValidationFailed("page must be ≥ 1", code="invalid_page")
    size = default_size if page_size is None else int(page_size)
    if size < 1:
        raise ValidationFailed("page_size must be ≥ 1", code="invalid_page_size")
    return p, min(size, max_size)


def parse_text(value: str | None, name: str, max_len: int = 200) -> str | None:
    if value is None:
        return None
    v = value.strip()
    if not v:
        return None
    if len(v) > max_len:
        raise ValidationFailed(f"{name} must be at most {max_len} characters", code=f"invalid_{name}")
    return v


def require_value(value: str | None, name: str, allowed: Iterable[str] | None = None) -> str:
    v = (value or "").strip()
    if not v:
        raise ValidationFailed(f"{name} is required", code=f"missing_{name}")
    if allowed is not None and v not in list(allowed):
        raise ValidationFailed(f"{name} must be one of {', '.join(allowed)}", code=f"invalid_{name}")
    if len(v) > 200:
        raise ValidationFailed(f"{name} must be at most 200 characters", code=f"invalid_{name}")
    return v

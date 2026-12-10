"""Who is calling.

On Databricks Apps the proxy authenticates the user and injects ``X-Forwarded-Email`` (and
``X-Forwarded-Preferred-Username``). Locally there is no proxy: ``ERPINV_DEV_USER`` is used. On Apps a request
without the header is anonymous — never the app service principal.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from fastapi import Request

from backend.core.config import get_settings

EMAIL_RE = re.compile(r"^[^@\s\"'<>\\,;()]+@[^@\s\"'<>\\,;()]+\.[^@\s\"'<>\\,;()]+$")
ANONYMOUS = "anonymous"


@dataclass(frozen=True)
class Actor:
    email: str
    display_name: str | None = None

    @property
    def anonymous(self) -> bool:
        return self.email == ANONYMOUS


def normalise_email(value: str | None) -> str:
    return (value or "").strip().strip('"').strip("'").lower()


def is_email(value: str | None) -> bool:
    return bool(value) and len(value or "") <= 254 and bool(EMAIL_RE.match(value or ""))


def actor_from_headers(headers) -> Actor:
    get = headers.headers.get if isinstance(headers, Request) else headers.get
    email = normalise_email(get("x-forwarded-email"))
    preferred = (get("x-forwarded-preferred-username") or "").strip()
    if not is_email(email) and is_email(normalise_email(preferred)):
        email = normalise_email(preferred)
    if not is_email(email):
        s = get_settings()
        email = s.dev_user if (s.dev_user and not s.on_databricks_apps) else ANONYMOUS
    display = preferred if preferred and normalise_email(preferred) != email else None
    return Actor(email=email, display_name=display)


def current_actor(request: Request) -> Actor:
    """FastAPI dependency: ``actor: Actor = Depends(current_actor)``."""
    return actor_from_headers(request)

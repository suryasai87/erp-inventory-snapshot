"""Effective admins = bootstrap admins from the environment ∪ active grants in ``<app_schema>.app_admin``.

``ERPINV_PLATFORM_ADMINS`` is set by the bundle to ``${workspace.current_user.userName},${var.platform_admins}``,
so the deployer (the first entry) is always an admin; the rest are optional extra bootstrap admins. Grants are
cached for 10 s and the cache is invalidated on every grant/revoke, so a grant works on the grantee's next click.
When the store is down, bootstrap admins still work (and every change answers 503). No email is hard-coded.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Literal

from psycopg import sql

from backend.core import appstore, lakebase
from backend.core.config import get_settings
from backend.core.errors import Forbidden
from backend.core.jsonutil import clean

log = logging.getLogger("erpinv.admins")
ADMIN_TTL_S = 10.0
AdminSource = Literal["deployer", "bootstrap", "granted"]

_lock = threading.Lock()
_cache: dict[str, Any] = {"at": 0.0, "rows": {}, "ok": False, "error": None}


def bootstrap() -> tuple[str, ...]:
    return get_settings().platform_admins


def deployer() -> str | None:
    return get_settings().deployer


def _load() -> dict[str, dict]:
    def q(conn):
        return lakebase.fetch_all(conn, sql.SQL(
            "SELECT email, granted_by, granted_at, reason FROM {} WHERE revoked_at IS NULL ORDER BY granted_at")
            .format(appstore.t("app_admin")))

    rows = appstore.read(q)
    return {str(r["email"]).lower(): clean(r) for r in rows}


def granted() -> dict[str, dict]:
    """Active grants ``{email: row}`` (TTL-cached; ``{}`` while the store is unreachable)."""
    with _lock:
        if time.time() - _cache["at"] < ADMIN_TTL_S:
            return dict(_cache["rows"])
    try:
        rows, ok, err = _load(), True, None
    except Exception as exc:  # noqa: BLE001 — store down: bootstrap admins still work
        rows, ok, err = {}, False, f"{type(exc).__name__}: {str(getattr(exc, 'message', exc))[:200]}"
        log.info("admin store unavailable: %s", err)
    with _lock:
        _cache.update(at=time.time(), rows=rows, ok=ok, error=err)
    return dict(rows)


def store_status() -> dict[str, Any]:
    granted()
    with _lock:
        return {"ok": bool(_cache["ok"]), "error": _cache["error"]}


def invalidate() -> None:
    with _lock:
        _cache.update(at=0.0)


def admin_source(email: str | None) -> AdminSource | None:
    e = (email or "").strip().lower()
    if not e:
        return None
    if e == deployer():
        return "deployer"
    if e in bootstrap():
        return "bootstrap"
    if e in granted():
        return "granted"
    return None


def is_admin(email: str | None) -> bool:
    return admin_source(email) is not None


def effective() -> set[str]:
    return set(bootstrap()) | set(granted())


def require_admin(actor: Any) -> None:
    email = getattr(actor, "email", actor)
    if not is_admin(str(email)):
        raise Forbidden("this action requires an app admin", code="admin_required")

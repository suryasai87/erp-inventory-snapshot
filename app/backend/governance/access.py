"""In-app admin delegation — any admin grants / revokes app admin to any email, no redeploy.

Rules (house standard): the deployer (first ``ERPINV_PLATFORM_ADMINS`` entry) and the bootstrap admins are admins
from the environment and cannot be revoked in the app (409); the last admin cannot be removed (409); a reason is
required on every change; every change is audited in the same transaction; any email domain is allowed (a user who
is not a workspace user yet gets a warning, not a refusal); while the store is down bootstrap admins still work and
every change answers 503. The workspace-user picker searches SCIM as the app service principal.
"""
from __future__ import annotations

import concurrent.futures
import itertools
import logging
import threading
import time
from typing import Any

from psycopg import sql

from backend.core import admins, appstore, audit, lakebase
from backend.core.config import get_settings, workspace_client
from backend.core.errors import Conflict, NotFound, ValidationFailed
from backend.core.identity import Actor, is_email, normalise_email
from backend.core.jsonutil import clean, today_utc

log = logging.getLogger("erpinv.access")

MIN_REASON = 10
MAX_REASON = 2000
SEARCH_MIN_CHARS = 2
SEARCH_MAX_CHARS = 64
SEARCH_LIMIT = 20
SEARCH_TTL_S = 60.0
SEARCH_TIMEOUT_S = 10.0
_search_cache: dict[str, tuple[float, dict]] = {}
_search_lock = threading.Lock()
_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="erpinv-scim")


def _validate(email: Any, reason: Any) -> tuple[str, str]:
    e = normalise_email(email if isinstance(email, str) else None)
    if not is_email(e):
        raise ValidationFailed("enter a valid email address", code="invalid_email")
    if not isinstance(reason, str) or len(reason.strip()) < MIN_REASON:
        raise ValidationFailed(f"a reason of at least {MIN_REASON} characters is required", code="invalid_reason")
    if len(reason) > MAX_REASON:
        raise ValidationFailed(f"reason must be at most {MAX_REASON} characters", code="invalid_reason")
    return e, reason.strip()


def list_admins(actor: Actor) -> dict[str, Any]:
    """``GET /api/admin/admins`` (admin only). Bootstrap admins always; granted ones while the store is readable."""
    admins.require_admin(actor)
    s = get_settings()
    boot, dep = admins.bootstrap(), admins.deployer()
    entries: list[dict] = [{"email": e, "source": "deployer" if e == dep else "bootstrap", "granted_by": None,
                            "granted_at": None, "reason": "deployment configuration (ERPINV_PLATFORM_ADMINS)",
                            "removable": False} for e in boot]
    try:
        rows = appstore.read(lambda conn: lakebase.fetch_all(conn, sql.SQL(
            "SELECT email, granted_by, granted_at, reason FROM {} WHERE revoked_at IS NULL ORDER BY granted_at, email")
            .format(appstore.t("app_admin"))))
        source = {"tier": "lakebase", "detail": f"Lakebase {s.lakebase_project}/{s.lakebase_branch} · schema "
                                                f"{s.app_schema}.app_admin + ERPINV_PLATFORM_ADMINS", "as_of": today_utc()}
        store = "lakebase"
    except Exception as exc:  # noqa: BLE001 — degrade: deployment admins only
        rows = []
        store = "unavailable"
        source = {"tier": "snapshot", "detail": f"Lakebase app store unavailable ({type(exc).__name__}) — showing the "
                                                "deployment admins only; grants and revokes answer 503",
                  "as_of": today_utc()}
    granted = [clean(r) for r in rows if str(r["email"]).lower() not in boot]
    total = len(boot) + len(granted)
    for r in granted:
        entries.append({"email": str(r["email"]).lower(), "source": "granted", "granted_by": r.get("granted_by"),
                        "granted_at": r.get("granted_at"), "reason": r.get("reason"), "removable": total > 1})
    return {"admins": entries, "deployer": dep, "store": store, "source": source}


def grant(actor: Actor, email: Any, reason: Any) -> dict[str, Any]:
    email_n, reason_n = _validate(email, reason)                              # 400
    with appstore.transaction() as conn:                                      # 503
        admins.require_admin(actor)                                           # 403
        if email_n in admins.bootstrap():
            raise Conflict(f"{email_n} is already an admin from the deployment configuration", code="already_admin")
        before = lakebase.fetch_all(conn, sql.SQL("SELECT email, granted_by, granted_at, revoked_by, revoked_at FROM {} "
                                                  "WHERE email = %s FOR UPDATE").format(appstore.t("app_admin")), (email_n,))
        if before and before[0]["revoked_at"] is None:
            raise Conflict(f"{email_n} is already an admin (granted by {before[0]['granted_by']})", code="already_admin")
        row = lakebase.fetch_all(conn, sql.SQL(
            "INSERT INTO {} (email, granted_by, granted_at, reason) VALUES (%s, %s, now(), %s) "
            "ON CONFLICT (email) DO UPDATE SET granted_by = EXCLUDED.granted_by, granted_at = now(), "
            "reason = EXCLUDED.reason, revoked_by = NULL, revoked_at = NULL, revoke_reason = NULL "
            "RETURNING email, granted_by, granted_at, reason").format(appstore.t("app_admin")),
            (email_n, actor.email, reason_n))[0]
        audit.record(conn, actor.email, "admin.grant", f"app_admin:{email_n}",
                     {"email": email_n, "reason": reason_n,
                      "previously_revoked_at": clean(before[0]["revoked_at"]) if before else None})
    admins.invalidate()
    out: dict[str, Any] = {**clean(row), "source": "granted", "removable": True}
    if is_workspace_user(email_n) is False:
        out["warning"] = (f"{email_n} is not a workspace user yet — admin access takes effect as soon as they are added "
                          "to the workspace and open the app")
    return out


def revoke(actor: Actor, email: Any, reason: Any) -> dict[str, Any]:
    email_n, reason_n = _validate(email, reason)                              # 400
    with appstore.transaction() as conn:                                      # 503
        admins.require_admin(actor)                                           # 403
        if email_n in admins.bootstrap():
            kind = "deployer" if email_n == admins.deployer() else "bootstrap"
            raise Conflict(f"{email_n} is a {kind} admin from the deployment configuration and can't be revoked in the app",
                           code="not_removable")                              # 409
        active = {str(r["email"]).lower() for r in lakebase.fetch_all(conn, sql.SQL(
            "SELECT email FROM {} WHERE revoked_at IS NULL FOR UPDATE").format(appstore.t("app_admin")))}
        if email_n not in active:
            raise NotFound(f"{email_n} has no active admin grant", code="not_granted")
        if not (set(admins.bootstrap()) | active) - {email_n}:
            raise Conflict("the last admin can't be removed — grant admin to someone else first", code="last_admin")
        conn.execute(sql.SQL("UPDATE {} SET revoked_by = %s, revoked_at = now(), revoke_reason = %s "
                             "WHERE email = %s AND revoked_at IS NULL").format(appstore.t("app_admin")),
                     (actor.email, reason_n, email_n))
        audit.record(conn, actor.email, "admin.revoke", f"app_admin:{email_n}", {"email": email_n, "reason": reason_n})
    admins.invalidate()
    return {"email": email_n, "revoked_by": actor.email, "reason": reason_n}


def audit_view(actor: Actor, limit: Any) -> dict[str, Any]:
    admins.require_admin(actor)
    try:
        n = int(limit) if limit is not None else 100
    except (TypeError, ValueError):
        raise ValidationFailed("limit must be an integer", code="invalid_limit") from None
    s = get_settings()
    try:
        rows = appstore.read(lambda conn: audit.recent(conn, n))
        return {"rows": rows, "store": "lakebase",
                "source": {"tier": "lakebase", "detail": f"Lakebase {s.lakebase_project}/{s.lakebase_branch} · schema "
                                                         f"{s.app_schema}.audit_event", "as_of": today_utc()}}
    except Exception as exc:  # noqa: BLE001
        return {"rows": [], "store": "unavailable",
                "source": {"tier": "snapshot", "detail": f"Lakebase app store unavailable ({type(exc).__name__}) — "
                                                         "the audit trail cannot be shown", "as_of": today_utc()}}


# ---------------------------------------------------------------------------------------------- directory (SCIM)

def sanitize_query(q: Any) -> str:
    """Strip characters that could break out of the SCIM filter string; cap the length."""
    text = q if isinstance(q, str) else ""
    return "".join(ch for ch in text if ch not in '"\\' and ch.isprintable()).strip()[:SEARCH_MAX_CHARS]


def _scim(filter_expr: str, limit: int) -> list[dict]:
    w = workspace_client()
    it = w.users.list(filter=filter_expr, attributes="userName,displayName", count=limit)
    out = []
    for u in itertools.islice(it, limit):          # the iterator pages forever otherwise
        name = normalise_email(getattr(u, "user_name", None))
        if name:
            out.append({"userName": name, "displayName": getattr(u, "display_name", None)})
    return out


def search_users(actor: Actor, q: Any) -> dict[str, Any]:
    """Type-ahead over the workspace directory (SCIM as the app SP; debounce in the UI; cached 60 s). Never 5xx."""
    admins.require_admin(actor)
    term = sanitize_query(q)
    if len(term) < SEARCH_MIN_CHARS:
        return {"users": [], "source": "none", "reason": f"type at least {SEARCH_MIN_CHARS} characters"}
    key = term.lower()
    with _search_lock:
        hit = _search_cache.get(key)
        if hit and time.time() - hit[0] < SEARCH_TTL_S:
            return {**hit[1], "users": list(hit[1]["users"])}
    expr = f'userName co "{term}" or displayName co "{term}"'
    try:
        users = _pool.submit(_scim, expr, SEARCH_LIMIT).result(timeout=SEARCH_TIMEOUT_S)
        out: dict[str, Any] = {"users": users, "source": "scim"}
    except Exception as exc:  # noqa: BLE001 — the directory degrades; typing any email still works
        out = {"users": [], "source": "none",
               "reason": f"workspace directory unavailable ({type(exc).__name__}) — type the full email instead"}
    with _search_lock:
        _search_cache[key] = (time.time(), out)
        if len(_search_cache) > 500:
            _search_cache.clear()
    return {**out, "users": list(out["users"])}


def is_workspace_user(email: str) -> bool | None:
    """True / False from SCIM, None when the directory can't be read."""
    try:
        users = _pool.submit(_scim, f'userName eq "{sanitize_query(email)}"', 1).result(timeout=SEARCH_TIMEOUT_S)
    except Exception:  # noqa: BLE001
        return None
    return any(u["userName"] == email for u in users)


def clear_cache() -> None:
    with _search_lock:
        _search_cache.clear()

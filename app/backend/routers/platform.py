"""Platform: health, identity, meta, Where-it-runs resources, the ER data model."""
from __future__ import annotations

import concurrent.futures
import threading
import time
from typing import Any

from fastapi import APIRouter, Depends

from backend.core import admins, appstore, reader
from backend.core.breakers import BREAKERS
from backend.core.config import get_settings
from backend.core.identity import Actor, current_actor
from backend.core.jsonutil import today_utc
from backend.data import snapshot
from backend.governance import data_model, resources
from backend.governance.rules import current_version
from backend.routers.common import safe_view
from backend.views import meta as meta_view

router = APIRouter(prefix="/api", tags=["platform"])

_LAKEBASE_TTL_S = 10.0
_WAREHOUSE_TTL_S = 120.0
_FIRST_PROBE_WAIT_S = 2.0
_probe_lock = threading.Lock()
_probes: dict[str, Any] = {"lakebase": (0.0, None), "warehouse": (0.0, None), "warehouse_running": False}
_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="erpinv-health")


def _lakebase_ok() -> bool:
    if BREAKERS["lakebase"].is_open():
        return False
    with _probe_lock:
        at, value = _probes["lakebase"]
    if value is not None and time.time() - at < _LAKEBASE_TTL_S:
        return bool(value)
    from backend.core import lakebase

    try:
        _pool.submit(lakebase.ping, 3.0).result(timeout=4.0)
        ok = True
    except Exception:  # noqa: BLE001
        ok = False
    with _probe_lock:
        _probes["lakebase"] = (time.time(), ok)
    return ok


def _warehouse_probe() -> None:
    from backend.core import warehouse

    try:
        warehouse.ping(timeout_s=30)
        ok = True
    except Exception:  # noqa: BLE001
        ok = False
    with _probe_lock:
        _probes["warehouse"] = (time.time(), ok)
        _probes["warehouse_running"] = False


def _warehouse_ok() -> bool:
    """Configured, circuit closed and the last background ping (≤ 2 min old) succeeded. Health never waits for a
    warehouse start-up: the ping runs in the background and the first answer assumes "up" if configured."""
    s = get_settings()
    if not s.warehouse_id or not s.catalog or BREAKERS["warehouse"].is_open():
        return False
    future = None
    with _probe_lock:
        at, value = _probes["warehouse"]
        if time.time() - at >= _WAREHOUSE_TTL_S and not _probes["warehouse_running"]:
            _probes["warehouse_running"] = True
            future = _pool.submit(_warehouse_probe)
    if value is None and future is not None:
        try:                                   # first call: wait briefly for the probe instead of guessing
            future.result(timeout=_FIRST_PROBE_WAIT_S)
        except Exception:  # noqa: BLE001 — still running (warehouse starting): report configured + closed
            return True
        with _probe_lock:
            value = _probes["warehouse"][1]
    return True if value is None else bool(value)


def reset_probes() -> None:
    with _probe_lock:
        _probes.update(lakebase=(0.0, None), warehouse=(0.0, None), warehouse_running=False)


@router.get("/health")
def health() -> dict[str, Any]:
    s = get_settings()
    try:
        tiers = {"lakebase": _lakebase_ok(), "warehouse": _warehouse_ok(), "snapshot": snapshot.available()}
    except Exception:  # noqa: BLE001 — health always answers
        tiers = {"lakebase": False, "warehouse": False, "snapshot": False}
    store = appstore.status()
    return {"status": "ok", "version": s.version, "tiers": tiers,
            "app_store": {k: store.get(k) for k in ("ok", "code", "missing", "no_privilege", "error", "checked_at",
                                                    "rule_version")},
            "breakers": {k: b.state() for k, b in BREAKERS.items()}, "pinned_tier": reader.pinned_tier(),
            "snapshot": snapshot.describe(), "allow_mutations": s.allow_mutations,
            "require_second_approver": s.require_second_approver, "app_name": s.app_name}


@router.get("/me")
def me(actor: Actor = Depends(current_actor)) -> dict[str, Any]:
    s = get_settings()
    src = admins.admin_source(actor.email) if not actor.anonymous else None
    return {"email": actor.email, "is_admin": src is not None, "admin_source": src,
            "display_name": actor.display_name, "signed_in": not actor.anonymous, "app_name": s.app_name,
            "version": s.version, "allow_mutations": s.allow_mutations,
            "require_second_approver": s.require_second_approver, "admin_store": admins.store_status()}


def _empty_meta() -> dict[str, Any]:
    from backend.core import catalog

    return {"latest_date": None, "dates": [], "fact_dates": [], "sources": [], "categories": list(catalog.categories()),
            "holding_types": list(catalog.holding_types()), "stock_statuses": [dict(x) for x in catalog.stock_statuses()],
            "uc_rule_version": None}


@router.get("/meta")
def meta() -> dict[str, Any]:
    out = safe_view("meta", meta_view.meta, _empty_meta)
    try:
        out["rule_version"] = appstore.read(current_version, timeout=3.0)
        out["rule_store"] = "lakebase"
    except Exception:  # noqa: BLE001 — fall back to the latest version synced to UC
        out["rule_version"] = int(out.get("uc_rule_version") or 0)
        out["rule_store"] = "unavailable"
    return out


@router.get("/platform/resources")
def platform_resources() -> dict[str, Any]:
    try:
        return resources.groups()
    except Exception as exc:  # noqa: BLE001 — Where-it-runs never fails the page
        return {"groups": [], "note": resources.NOTE, "reason": f"{type(exc).__name__}"}


def _row_counts() -> tuple[dict[str, int], dict[str, Any]]:
    """Live row counts of the serving + app schemas from Postgres statistics; else the snapshot manifest counts."""
    s = get_settings()
    from backend.core import lakebase

    def q(conn):
        return lakebase.fetch_all(
            conn, "SELECT n.nspname AS schema_name, c.relname AS table_name, "
                  "GREATEST(COALESCE(st.n_live_tup, 0), c.reltuples::bigint, 0) AS row_count "
                  "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                  "LEFT JOIN pg_stat_user_tables st ON st.relid = c.oid "
                  "WHERE n.nspname IN (%(serving)s, %(app)s) AND c.relkind IN ('r', 'p', 'm')",
            {"serving": s.serving_schema, "app": s.app_schema})

    try:
        rows = appstore.read(q, timeout=3.0)
        counts = {str(r["table_name"]): int(r["row_count"]) for r in rows}
        return counts, {"tier": "lakebase", "detail": f"model/*.yml shipped with the app; row counts from Lakebase "
                                                      f"statistics ({s.serving_schema}, {s.app_schema})",
                        "as_of": today_utc()}
    except Exception as exc:  # noqa: BLE001
        m = snapshot.manifest()
        counts = {str(k): int(v) for k, v in (m.get("tables") or {}).items() if isinstance(v, (int, float))}
        return counts, {"tier": "snapshot", "detail": f"model/*.yml shipped with the app; Lakebase unavailable "
                                                      f"({type(exc).__name__}) — row counts from the shipped snapshot "
                                                      "manifest" if counts else "model/*.yml shipped with the app; "
                                                      "row counts unavailable",
                        "as_of": snapshot.latest_date() or today_utc()}


@router.get("/data-model")
def get_data_model() -> dict[str, Any]:
    try:
        data = data_model.data_model()
        counts, src = _row_counts()
        tables = [{**t, "row_count": counts.get(t["name"])} for t in data["tables"]]
        return {**data, "tables": tables, "source": src}
    except Exception as exc:  # noqa: BLE001
        return {"domains": [], "tables": [], "relationships": [], "primary_keys": {},
                "architecture": {"nodes": [], "edges": []},
                "source": {"tier": "snapshot", "detail": f"data model unavailable ({type(exc).__name__})",
                           "as_of": today_utc()}}

"""THE read choke point: Lakebase serving (``erp_inv_serving``) → SQL warehouse (UC gold) → shipped snapshot.

A *view* is a function ``view(tier) -> data`` that issues portable SQL (``core.sqlq``) through ``tier.query`` /
``tier.many``. ``run(name, view)`` executes it on the first tier that can answer and returns ``(data, source)``
where ``source = {"tier", "detail", "as_of"}``. The same view code therefore runs on Postgres, Databricks SQL and the
snapshot's SQLite engine, and every tier returns identical shapes (values coerced by the column contract).

Failure handling:

* a transient failure (connection, pool timeout, statement timeout, warehouse error) counts towards that tier's
  circuit breaker — 2 failures open it for 30 s, so a dead tier adds no latency to the following calls;
* a provisioning gap (Postgres ``42P01`` / ``42501`` …, warehouse ``TABLE_OR_VIEW_NOT_FOUND`` / ``PERMISSION_DENIED``)
  falls through for that call only, without opening the breaker;
* the snapshot tier always answers (possibly empty, with ``detail`` saying why); if the view itself cannot be
  computed even there, ``ViewUnavailable`` is raised and the router answers a contract-shaped empty payload.

Results are TTL-cached (``ERPINV_CACHE_TTL_S``). ``ERPINV_FORCE_TIER`` / ``tier_override()`` pin the tier.
"""
from __future__ import annotations

import contextvars
import copy
import logging
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any, Callable, Iterator, TypeVar

import psycopg

from backend.core import catalog, sqlq
from backend.core.breakers import BREAKERS
from backend.core.config import TIER_NAMES, get_settings
from backend.core.errors import NOT_PROVISIONED_SQLSTATES, AppError, sqlstate_of
from backend.core.jsonutil import clean, coerce, digits_for, number, today_utc
from backend.data import snapshot

log = logging.getLogger("erpinv.reader")
T = TypeVar("T")
LATEST_TTL_S = 30.0


class ViewUnavailable(RuntimeError):
    """No tier (not even the shipped snapshot) could compute the view."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons) or "no tier available")
        self.reasons = reasons


class TierCannotServe(RuntimeError):
    """The view needs something this tier does not have (e.g. a table that is not synced) — skip, no breaker."""


# --------------------------------------------------------------------------------------------- tier pinning

_override: contextvars.ContextVar[str | None] = contextvars.ContextVar("erpinv_tier_override", default=None)


@contextmanager
def tier_override(tier: str | None) -> Iterator[None]:
    if tier is not None and tier not in TIER_NAMES:
        raise ValueError(f"unknown tier {tier!r}")
    token = _override.set(tier)
    try:
        yield
    finally:
        _override.reset(token)


def pinned_tier() -> str | None:
    return _override.get() or get_settings().force_tier


def _plan() -> list[str]:
    pin = pinned_tier()
    return [pin] if pin else list(TIER_NAMES)


# --------------------------------------------------------------------------------------------- row coercion

def coerce_row(row: dict[str, Any], types: dict[str, str] | None = None) -> dict[str, Any]:
    known = catalog.column_types()
    out: dict[str, Any] = {}
    for k, v in row.items():
        t = (types or {}).get(k) or known.get(k)
        if t:
            out[k] = coerce(v, t, k)
            continue
        v = clean(v)
        if isinstance(v, float) and digits_for(k) is not None:
            v = number(v, k)
        out[k] = v
    return out


# --------------------------------------------------------------------------------------------- tiers

_latest_cache: dict[str, tuple[float, str | None]] = {}
_latest_lock = threading.Lock()


class Tier:
    name = "tier"
    dialect: sqlq.Dialect = "sqlite"

    def __init__(self) -> None:
        self.notes: list[str] = []
        self._latest: tuple[bool, str | None] = (False, None)

    def ref(self, table: str) -> str:  # pragma: no cover — abstract
        raise NotImplementedError

    def _execute(self, stmt: str, params: dict[str, Any]) -> list[dict]:  # pragma: no cover — abstract
        raise NotImplementedError

    def query(self, text: str, params: dict[str, Any] | None = None,
              types: dict[str, str] | None = None) -> list[dict]:
        stmt, bound = sqlq.render(text, params, self.dialect, self.ref)
        return [coerce_row(r, types) for r in self._execute(stmt, bound)]

    def one(self, text: str, params: dict[str, Any] | None = None,
            types: dict[str, str] | None = None) -> dict | None:
        rows = self.query(text, params, types)
        return rows[0] if rows else None

    def many(self, items: dict[str, tuple]) -> dict[str, list[dict]]:
        """``{key: (text, params[, types])}`` → ``{key: rows}`` (parallel on the warehouse)."""
        return {k: self.query(*spec) for k, spec in items.items()}

    def note(self, text: str) -> None:
        if text and text not in self.notes:
            self.notes.append(text)

    def latest_date(self) -> str | None:
        """Latest ``snapshot_date`` this tier holds (``MAX`` of the daily aggregate; cached 30 s per tier)."""
        if self._latest[0]:
            return self._latest[1]
        with _latest_lock:
            hit = _latest_cache.get(self.name)
        if hit and time.time() - hit[0] < LATEST_TTL_S:
            self._latest = (True, hit[1])
            return hit[1]
        row = self.one("SELECT MAX(a.snapshot_date) AS latest FROM {agg_inventory_daily} a", types={"latest": "DATE"})
        value = row["latest"] if row else None
        with _latest_lock:
            _latest_cache[self.name] = (time.time(), value)
        self._latest = (True, value)
        return value


class LakebaseTier(Tier):
    name = "lakebase"
    dialect = "postgres"

    def __init__(self, conn: psycopg.Connection) -> None:
        super().__init__()
        self.conn = conn
        self.schema = get_settings().serving_schema

    def ref(self, table: str) -> str:
        spec = catalog.spec(table)
        if not spec.serve:
            raise TierCannotServe(f"{table} is not synced to Lakebase")
        return f'"{self.schema}"."{table}"'

    def _execute(self, stmt: str, params: dict[str, Any]) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute(stmt, params or None)
            if cur.description is None:
                return []
            cols = [d.name for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]


class WarehouseTier(Tier):
    name = "warehouse"
    dialect = "databricks"

    def ref(self, table: str) -> str:
        s = get_settings()
        spec = catalog.spec(table)
        return s.uc_table(table, s.silver_schema if spec.layer == "silver" else s.gold_schema)

    def _execute(self, stmt: str, params: dict[str, Any]) -> list[dict]:
        from backend.core import warehouse

        return warehouse.query(stmt, params or None)

    def many(self, items: dict[str, tuple]) -> dict[str, list[dict]]:
        if len(items) <= 1:
            return super().many(items)
        with ThreadPoolExecutor(max_workers=min(6, len(items)), thread_name_prefix="erpinv-wh") as pool:
            futures = {k: pool.submit(contextvars.copy_context().run, self.query, *spec) for k, spec in items.items()}
            return {k: f.result() for k, f in futures.items()}


class SnapshotTier(Tier):
    name = "snapshot"
    dialect = "sqlite"

    def __init__(self, engine: snapshot.SnapshotEngine) -> None:
        super().__init__()
        self.engine = engine

    def ref(self, table: str) -> str:
        catalog.spec(table)
        return f'"{table}"'

    def _execute(self, stmt: str, params: dict[str, Any]) -> list[dict]:
        return self.engine.query(stmt, params)

    def latest_date(self) -> str | None:
        value = super().latest_date()
        return value or snapshot.latest_date()

    def covers(self, date: str | None) -> bool:
        """The shipped fact holds the latest date only."""
        return date is None or date == self.latest_date()


# --------------------------------------------------------------------------------------------- failure classification

def _describe(exc: BaseException) -> str:
    state = sqlstate_of(exc)
    kind = getattr(exc, "kind", None)
    tag = f" [{state}]" if state else (f" [{kind}]" if kind else "")
    text = getattr(exc, "message", None) or str(exc)
    return f"{type(exc).__name__}{tag}: {' '.join(str(text).split())[:180]}"


def _is_provisioning_gap(exc: BaseException) -> bool:
    if sqlstate_of(exc) in NOT_PROVISIONED_SQLSTATES:
        return True
    if isinstance(exc, AppError) and exc.code in ("not_configured", "not_provisioned"):
        return True
    return getattr(exc, "kind", None) in ("not_found", "permission", "not_configured")


def _is_store_error(exc: BaseException) -> bool:
    from backend.core.warehouse import WarehouseError

    return isinstance(exc, (psycopg.Error, WarehouseError, AppError, TimeoutError, OSError, ConnectionError)) or \
        type(exc).__module__.startswith(("psycopg_pool", "databricks"))


# --------------------------------------------------------------------------------------------- cache

_cache: dict[tuple, tuple[float, Any, dict]] = {}
_cache_lock = threading.Lock()


def invalidate(prefix: str | None = None) -> None:
    with _cache_lock:
        for k in [k for k in _cache if prefix is None or str(k[0]).startswith(prefix)]:
            _cache.pop(k, None)
    with _latest_lock:
        if prefix is None:
            _latest_cache.clear()


def _source(tier: Tier | None, tier_name: str, reasons: list[str]) -> dict[str, Any]:
    s = get_settings()
    if tier_name == "lakebase":
        detail = f"Lakebase {s.lakebase_project}/{s.lakebase_branch} · schema {s.serving_schema} (synced from Unity Catalog)"
    elif tier_name == "warehouse":
        detail = f"SQL warehouse · Unity Catalog {s.catalog}.{s.gold_schema}"
    else:
        m = snapshot.manifest()
        if snapshot.available():
            detail = (f"Shipped snapshot exported {m.get('exported_at') or 'at build time'} "
                      f"(latest date {snapshot.latest_date() or '?'} + 90-day aggregates only)")
        else:
            detail = "No shipped snapshot in this build — empty result"
    if reasons:
        detail += " — fell back because " + "; ".join(r for r in reasons if r)
    if tier is not None and tier.notes:
        detail += " — " + "; ".join(tier.notes)
    as_of = None
    if tier is not None:
        try:
            as_of = tier.latest_date()
        except Exception:  # noqa: BLE001 — as_of is informative only
            as_of = None
    return {"tier": tier_name, "detail": detail,
            "as_of": as_of or (snapshot.latest_date() if tier_name == "snapshot" else None) or today_utc()}


def run(name: str, view: Callable[[Tier], T], key: tuple = (), cache: bool = True) -> tuple[T, dict[str, Any]]:
    """Run ``view`` on the first tier that answers → ``(data, source)``. Raises ViewUnavailable only when even the
    snapshot tier cannot compute it; 4xx ``AppError`` raised by the view propagate unchanged."""
    s = get_settings()
    ckey = (name, key, pinned_tier())
    ttl = s.cache_ttl_s if cache else 0
    if ttl > 0:
        with _cache_lock:
            hit = _cache.get(ckey)
        if hit and time.time() - hit[0] < ttl:
            return copy.deepcopy(hit[1]), dict(hit[2])

    reasons: list[str] = []
    for tier_name in _plan():
        tier: Tier | None = None
        try:
            if tier_name == "lakebase":
                if BREAKERS["lakebase"].is_open():
                    reasons.append(f"Lakebase: circuit open ({BREAKERS['lakebase'].last_error or 'unavailable'})")
                    continue
                from backend.core import lakebase

                with lakebase.connection() as conn:
                    tier = LakebaseTier(conn)
                    data = view(tier)
                    src = _source(tier, tier_name, reasons)
                BREAKERS["lakebase"].ok()
            elif tier_name == "warehouse":
                if not s.warehouse_id or not s.catalog:
                    reasons.append("warehouse: ERPINV_WAREHOUSE_ID / ERPINV_CATALOG not configured")
                    continue
                if BREAKERS["warehouse"].is_open():
                    reasons.append(f"warehouse: circuit open ({BREAKERS['warehouse'].last_error or 'unavailable'})")
                    continue
                tier = WarehouseTier()
                data = view(tier)
                src = _source(tier, tier_name, reasons)
                BREAKERS["warehouse"].ok()
            else:
                tier = SnapshotTier(snapshot.engine())
                data = view(tier)
                src = _source(tier, tier_name, reasons)
        except AppError as exc:
            if exc.status < 500:
                raise
            reasons.append(f"{tier_name}: {_describe(exc)}")
            if tier_name in BREAKERS and not _is_provisioning_gap(exc) and not getattr(exc, "breaker_counted", False):
                BREAKERS[tier_name].fail(_describe(exc))
            continue
        except Exception as exc:  # noqa: BLE001 — a failing tier means the next one answers
            why = _describe(exc)
            reasons.append(f"{tier_name}: {why}")
            if isinstance(exc, (TierCannotServe, sqlq.SqlError)) or _is_provisioning_gap(exc):
                log.info("tier %s cannot serve %s: %s", tier_name, name, why)
            elif tier_name in BREAKERS and _is_store_error(exc) and not isinstance(exc, sqlite3.Error):
                if not getattr(exc, "breaker_counted", False):
                    BREAKERS[tier_name].fail(why)
                log.warning("tier %s failed for %s: %s", tier_name, name, why)
            else:
                log.exception("view %s failed on tier %s", name, tier_name)
            continue
        if ttl > 0:
            with _cache_lock:
                _cache[ckey] = (time.time(), copy.deepcopy(data), dict(src))
                if len(_cache) > 1000:
                    for k in sorted(_cache, key=lambda k: _cache[k][0])[:250]:
                        _cache.pop(k, None)
        return data, src
    raise ViewUnavailable(reasons)


def empty_source(reasons: list[str] | str) -> dict[str, Any]:
    """``source`` for a contract-shaped empty payload when no tier could compute a view."""
    rs = [reasons] if isinstance(reasons, str) else list(reasons)
    return _source(None, "snapshot", ["view unavailable"] + rs)


def tier_status() -> dict[str, Any]:
    return {"breakers": {k: b.state() for k, b in BREAKERS.items()}, "pinned": pinned_tier(),
            "snapshot": snapshot.describe()}


def reset() -> None:
    """Tests: clear caches and breakers."""
    invalidate()
    for b in BREAKERS.values():
        b.reset()
    snapshot.clear_cache()

"""The Lakebase app-native store — schema ``ERPINV_APP_SCHEMA`` (default ``erpinv_app``): governed nettable rules,
rule versions, change requests, in-app admins and the audit trail (DDL: ``model/lakebase_app.sql``).

The app never runs DDL. The setup job creates and seeds the schema as the project owner and grants the app service
principal USAGE + DML. At startup (background thread, ``app.py``) and lazily on the first write afterwards the app
checks that every table exists and is writable:

* a missing table / privilege (SQLSTATE ``42P01`` / ``42501``, or a failed privilege check) ⇒ every write answers
  **503 "run the setup job"** (code ``not_provisioned``) and reads fall back (rules → UC ``ref_nettable_rule``,
  admins → bootstrap admins only, audit → empty);
* Lakebase unreachable ⇒ 503 ``store_unavailable``; ``ERPINV_ALLOW_MUTATIONS=false`` ⇒ 503 ``kiosk`` (first).
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator, TypeVar

import psycopg
from psycopg import sql

from backend.core import catalog, lakebase
from backend.core.config import get_settings
from backend.core.errors import (NOT_PROVISIONED_SQLSTATES, AppError, StoreUnavailable, classify_store_error,
                                 sqlstate_of)
from backend.core.jsonutil import now_iso

log = logging.getLogger("erpinv.appstore")
T = TypeVar("T")
RECHECK_S = 15.0
# privileges the app needs per table (audit is append-only from the app's side)
_NEEDS = {"audit_event": ("SELECT", "INSERT"), "rule_version": ("SELECT", "INSERT")}
_DEFAULT_NEEDS = ("SELECT", "INSERT", "UPDATE")

_lock = threading.Lock()
_state: dict[str, Any] = {"ok": None, "code": None, "missing": [], "no_privilege": [], "error": None,
                          "checked_at": None, "_t": 0.0, "rule_version": None}


def t(name: str) -> sql.Composed:
    """``"<app_schema>"."<table>"`` as a psycopg composable."""
    return sql.SQL("{}.{}").format(sql.Identifier(get_settings().app_schema), sql.Identifier(name))


def require_writable() -> None:
    if not get_settings().allow_mutations:
        raise StoreUnavailable("this deployment is read-only (ERPINV_ALLOW_MUTATIONS=false)", code="kiosk")


def check() -> dict[str, Any]:
    """Probe the app schema (tables, privileges incl. bigserial sequences, seeded version). Never raises."""
    schema = get_settings().app_schema
    tables = list(catalog.LAKEBASE_APP_TABLES)
    result: dict[str, Any] = {"ok": False, "code": None, "missing": [], "no_privilege": [], "error": None,
                              "rule_version": None}
    try:
        with lakebase.connection(timeout=5.0) as conn:
            found = {r["relname"]: r for r in lakebase.fetch_all(
                conn,
                "SELECT c.relname, c.oid::bigint AS oid, "
                "has_table_privilege(c.oid, 'SELECT') AS can_select, "
                "has_table_privilege(c.oid, 'INSERT') AS can_insert, "
                "has_table_privilege(c.oid, 'UPDATE') AS can_update "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = %(schema)s AND c.relname = ANY(%(tables)s) AND c.relkind IN ('r', 'p')",
                {"schema": schema, "tables": tables})}
            usage = lakebase.fetch_all(
                conn, "SELECT n.nspname, has_schema_privilege(n.oid, 'USAGE') AS usage FROM pg_namespace n "
                      "WHERE n.nspname = %(schema)s", {"schema": schema})
            result["missing"] = [x for x in tables if x not in found]
            no_priv: list[str] = []
            if usage and not usage[0]["usage"]:
                no_priv.append(f"USAGE on schema {schema}")
            for name, r in found.items():
                for priv in _NEEDS.get(name, _DEFAULT_NEEDS):
                    if not r[f"can_{priv.lower()}"]:
                        no_priv.append(f"{priv} on {schema}.{name}")
            for name, col in (("rule_change_request", "request_id"), ("audit_event", "event_id")):
                if name in found:
                    seq = lakebase.fetch_all(
                        conn, "SELECT pg_get_serial_sequence(%(t)s, %(c)s) AS seq", {"t": f'"{schema}"."{name}"', "c": col})
                    seq_name = seq[0]["seq"] if seq else None
                    if seq_name:
                        ok = lakebase.fetch_all(conn, "SELECT has_sequence_privilege(%(s)s, 'USAGE') AS ok", {"s": seq_name})
                        if ok and not ok[0]["ok"]:
                            no_priv.append(f"USAGE on sequence {seq_name}")
            result["no_privilege"] = no_priv
            if not result["missing"] and not no_priv:
                rv = lakebase.fetch_all(conn, sql.SQL("SELECT MAX(rule_version) AS v FROM {}").format(t("rule_version")))
                result["rule_version"] = rv[0]["v"] if rv else None
                result["ok"] = True
            else:
                result["code"] = "not_provisioned"
    except Exception as exc:  # noqa: BLE001 — a probe never raises
        state = sqlstate_of(exc)
        result["code"] = "not_provisioned" if state in NOT_PROVISIONED_SQLSTATES else "store_unavailable"
        result["error"] = f"{type(exc).__name__}: {' '.join(str(getattr(exc, 'message', exc)).split())[:200]}"
    with _lock:
        _state.update(result, checked_at=now_iso(), _t=time.time())
    if not result["ok"]:
        log.warning("Lakebase app store not ready: %s", {k: v for k, v in result.items() if v})
    return dict(result)


def status(max_age_s: float | None = None) -> dict[str, Any]:
    """Last probe result (re-probed when older than ``max_age_s``; None = never re-probe here)."""
    with _lock:
        snap = dict(_state)
    if snap["ok"] is None or (max_age_s is not None and time.time() - snap["_t"] > max_age_s):
        return check()
    snap.pop("_t", None)
    return snap


def mark_unready(exc: BaseException) -> None:
    with _lock:
        _state.update(ok=False, code="not_provisioned" if sqlstate_of(exc) in NOT_PROVISIONED_SQLSTATES
                      else "store_unavailable", error=f"{type(exc).__name__}: {str(exc)[:200]}", _t=0.0)


def require_ready() -> None:
    """503 unless the app schema is provisioned and Lakebase reachable (re-probes a failed state every 15 s)."""
    with _lock:
        snap = dict(_state)
    age = time.time() - snap["_t"]
    if snap["ok"] is True and age < 300:
        return
    if snap["ok"] is None or snap["ok"] is True or age >= RECHECK_S:
        snap = check()
    if snap.get("ok"):
        return
    schema = get_settings().app_schema
    if snap.get("code") == "not_provisioned":
        gaps = []
        if snap.get("missing"):
            gaps.append("missing tables " + ", ".join(snap["missing"]))
        if snap.get("no_privilege"):
            gaps.append("missing privileges " + ", ".join(snap["no_privilege"]))
        if snap.get("error"):
            gaps.append(snap["error"])
        raise StoreUnavailable(f"the Lakebase app schema {schema} is not set up for this app ({'; '.join(gaps)}) — "
                               "run the setup job", code="not_provisioned")
    raise StoreUnavailable(f"Lakebase is unavailable ({snap.get('error') or 'unreachable'}) — try again shortly",
                           code="store_unavailable")


@contextmanager
def transaction() -> Iterator[psycopg.Connection]:
    """One governed-write transaction: 503 kiosk → 503 not provisioned / store down → the caller's block."""
    require_writable()
    require_ready()
    with lakebase.connection() as conn:
        try:
            with conn.transaction():
                yield conn
        except AppError:
            raise
        except psycopg.Error as exc:
            if sqlstate_of(exc) in NOT_PROVISIONED_SQLSTATES:
                mark_unready(exc)
            raise classify_store_error(exc) from exc


def read(fn: Callable[[psycopg.Connection], T], timeout: float = 5.0) -> T:
    """Run a read against the app schema (raises on any failure — callers degrade)."""
    with lakebase.connection(timeout=timeout) as conn:
        try:
            return fn(conn)
        except psycopg.Error as exc:
            if sqlstate_of(exc) in NOT_PROVISIONED_SQLSTATES:
                mark_unready(exc)
            raise


def reset() -> None:
    """Tests: forget the last probe."""
    with _lock:
        _state.update(ok=None, code=None, missing=[], no_privilege=[], error=None, checked_at=None, _t=0.0,
                      rule_version=None)

"""Lakebase (autoscaling Postgres) connection pool for the live branch.

* Host: resolved at runtime from the endpoint API (``w.postgres.get_endpoint(projects/<p>/branches/<b>/endpoints/<e>)``
  → ``status.hosts.host``); on Databricks Apps the ``postgres`` resource also injects ``PGHOST``, used if the API
  is unreachable. ``ERPINV_LAKEBASE_HOST`` pins it (local debugging).
* User: ``PGUSER`` → ``DATABRICKS_CLIENT_ID`` (the app service principal on Apps, a LAKEBASE_OAUTH_V1 identity role)
  → ``ERPINV_LAKEBASE_USER`` → the CLI user locally.
* Password: a short-lived OAuth credential from ``w.postgres.generate_database_credential(endpoint=…)``, minted per
  physical connection from a cache refreshed 5 minutes before expiry; ``max_lifetime`` (50 min) keeps every pooled
  connection under the ~1 h credential TTL.
* ``check=ConnectionPool.check_connection``: a scaled-to-zero endpoint drops idle connections.
* Reads run with ``statement_timeout`` 30 s.
"""
from __future__ import annotations

import calendar
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg
from psycopg_pool import ConnectionPool

from backend.core.breakers import BREAKERS
from backend.core.config import get_settings, workspace_client
from backend.core.errors import AppError, StoreUnavailable
from backend.core.jsonutil import parse_ts

log = logging.getLogger("erpinv.lakebase")

_TOKEN_CUSHION_S = 300
_DEFAULT_TOKEN_TTL_S = 3300
_MAX_LIFETIME_S = 3000
_CONNECT_TIMEOUT_S = 8
_POOL_TIMEOUT_S = 10.0
_STATEMENT_TIMEOUT_MS = 30000


class _Live:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._host: str | None = None
        self._hostaddr: str | None = None
        self._token: str | None = None
        self._token_exp = 0.0
        self._pool: ConnectionPool | None = None

    def host(self) -> str:
        with self._lock:
            if self._host is None:
                s = get_settings()
                pinned = os.environ.get("ERPINV_LAKEBASE_HOST")
                if pinned:
                    self._host = pinned
                else:
                    if not s.lakebase_project:
                        raise StoreUnavailable("ERPINV_LAKEBASE_PROJECT is not configured", code="not_configured")
                    try:
                        ep = workspace_client().postgres.get_endpoint(name=s.endpoint_path)
                        host = getattr(getattr(getattr(ep, "status", None), "hosts", None), "host", None)
                        if not host:
                            raise StoreUnavailable(f"endpoint {s.endpoint_path} has no host yet")
                        self._host = str(host)
                    except Exception:
                        if os.environ.get("PGHOST"):
                            self._host = os.environ["PGHOST"]
                        else:
                            raise
                self._hostaddr = _fallback_hostaddr(self._host)
            return self._host

    def token(self) -> str:
        with self._lock:
            if self._token is None or time.time() > self._token_exp - _TOKEN_CUSHION_S:
                cred = workspace_client().postgres.generate_database_credential(endpoint=get_settings().endpoint_path)
                token = getattr(cred, "token", None)
                if not token:
                    raise StoreUnavailable("Lakebase did not return a database credential")
                exp_raw = getattr(cred, "expire_time", None)
                if exp_raw is not None and hasattr(exp_raw, "ToJsonString"):
                    exp_raw = exp_raw.ToJsonString()
                exp = parse_ts(exp_raw)
                self._token_exp = float(calendar.timegm(exp.timetuple())) if exp else time.time() + _DEFAULT_TOKEN_TTL_S
                self._token = str(token)
            return self._token

    def conninfo(self) -> str:
        s = get_settings()
        parts = {"host": self.host(), "port": os.environ.get("PGPORT", "5432"), "dbname": s.lakebase_database,
                 "user": pg_user(), "sslmode": "require", "connect_timeout": str(_CONNECT_TIMEOUT_S),
                 "application_name": s.app_name[:60], "options": f"-c statement_timeout={_STATEMENT_TIMEOUT_MS}"}
        if self._hostaddr:
            parts["hostaddr"] = self._hostaddr
        return psycopg.conninfo.make_conninfo(**parts)

    def pool(self) -> ConnectionPool:
        with self._lock:
            if self._pool is None:
                live = self

                class _TokenConnection(psycopg.Connection):  # type: ignore[type-arg]
                    """Mints (or reuses) a valid OAuth credential for every new physical connection."""

                    @classmethod
                    def connect(cls, conninfo: str = "", **kwargs: Any):  # type: ignore[override]
                        kwargs["password"] = live.token()
                        return super().connect(conninfo, **kwargs)

                self._pool = ConnectionPool(
                    self.conninfo(), connection_class=_TokenConnection, kwargs={"autocommit": True},
                    min_size=1, max_size=10, max_lifetime=_MAX_LIFETIME_S, max_idle=300, timeout=_POOL_TIMEOUT_S,
                    check=ConnectionPool.check_connection, name="erpinv-lakebase", open=True, reconnect_timeout=60)
            return self._pool

    def close(self) -> None:
        with self._lock:
            pool, self._pool = self._pool, None
            self._token, self._token_exp, self._host = None, 0.0, None
        if pool is not None:
            try:
                pool.close(timeout=2)
            except Exception:  # noqa: BLE001
                log.debug("pool close failed", exc_info=True)


_live = _Live()


def _fallback_hostaddr(host: str) -> str | None:
    """macOS resolvers sometimes fail on Lakebase's long host names: resolve with ``dig`` and pin ``hostaddr`` (TLS
    still uses ``host`` for SNI). Never used on Databricks Apps."""
    if get_settings().on_databricks_apps:
        return None
    try:
        socket.getaddrinfo(host, 5432)
        return None
    except OSError:
        pass
    dig = shutil.which("dig")
    if not dig:
        return None
    try:
        out = subprocess.run([dig, "+short", host], capture_output=True, text=True, timeout=5).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out:
        if line.count(".") == 3 and all(p.isdigit() for p in line.split(".")):
            return line
    return None


def pg_user() -> str:
    for var in ("PGUSER", "DATABRICKS_CLIENT_ID", "ERPINV_LAKEBASE_USER"):
        if os.environ.get(var):
            return os.environ[var]
    return workspace_client().current_user.me().user_name or ""


def pool() -> ConnectionPool:
    """The (cached) pool of the live branch. Raises StoreUnavailable when it cannot be built."""
    try:
        return _live.pool()
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise StoreUnavailable(f"Lakebase unavailable: {type(exc).__name__}: {' '.join(str(exc).split())[:200]}") from exc


@contextmanager
def connection(timeout: float | None = None) -> Iterator[psycopg.Connection]:
    """A pooled autocommit connection (``with conn.transaction():`` for writes).

    Raises StoreUnavailable when no connection can be obtained — immediately while the Lakebase circuit breaker is
    open (2 failed acquisitions → 30 s). Errors raised by the caller's statements propagate unchanged."""
    breaker = BREAKERS["lakebase"]
    if breaker.is_open():
        err = StoreUnavailable(f"Lakebase unavailable (circuit open after repeated failures: "
                               f"{breaker.last_error or 'unavailable'})", code="circuit_open")
        err.breaker_counted = True  # type: ignore[attr-defined]
        raise err
    try:
        p = pool()
        conn = p.getconn(timeout=timeout or _POOL_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        err = exc if isinstance(exc, AppError) else StoreUnavailable(
            f"Lakebase unavailable: {type(exc).__name__}: {' '.join(str(exc).split())[:200]}")
        if not (isinstance(err, AppError) and err.code == "not_configured"):
            breaker.fail(err.message if isinstance(err, AppError) else str(err))
            err.breaker_counted = True  # type: ignore[attr-defined]
        if err is exc:
            raise
        raise err from exc
    breaker.ok()
    try:
        yield conn
    finally:
        try:
            p.putconn(conn)
        except Exception:  # noqa: BLE001 — returning to a closed pool closes the connection
            log.debug("putconn failed", exc_info=True)


def fetch_all(conn: psycopg.Connection, query: Any, params: Any = None) -> list[dict]:
    """Run a statement and return dict rows (``[]`` for statements without a result)."""
    with conn.cursor() as cur:
        cur.execute(query, params)
        if cur.description is None:
            return []
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def close() -> None:
    _live.close()


def ping(timeout: float = 5.0) -> float:
    """``SELECT 1`` round trip in ms (raises StoreUnavailable / psycopg errors)."""
    t0 = time.perf_counter()
    with connection(timeout=timeout) as conn:
        conn.execute("SELECT 1")
    return (time.perf_counter() - t0) * 1000.0

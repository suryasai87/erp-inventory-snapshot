"""Backend test fixtures — offline by default (``scripts/test_backend.sh``).

Nothing touches the network: ``DATABRICKS_HOST`` and every credential variable are unset, the workspace client is a
fake (``fakes.FakeWorkspace``), and the three read tiers are:

* Lakebase  → a throwaway **local PostgreSQL** cluster (``initdb`` in a temp dir, unix socket only) holding the
  serving schema (synced-table shapes + PKs) and the app schema built from ``model/lakebase_app.sql`` — so rows come
  back with real Postgres types (Decimal / date / datetime) and the governed writes run with real ``FOR UPDATE``,
  partial UNIQUE indexes, jsonb and sequences. Tests that need it skip only when no PostgreSQL binaries exist
  (``ERPINV_TEST_PG_BIN`` or Homebrew ``postgresql@15+``);
* warehouse → ``fakes.FakeStatementExecution`` (string results, typed manifest) over an SQLite copy of the fixture;
* snapshot  → the shipped-snapshot format written from the same fixture (fact = latest date only).

By default (no ``stores`` fixture) Lakebase and the warehouse are DOWN, so reads come from the snapshot tier.
``-m live`` tests (tests/backend/live) hit the real workspace and are skipped unless selected.
"""
from __future__ import annotations

import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "app", ROOT / "tests" / "backend", ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fakes import FakeStatementExecution, FakeWorkspace  # noqa: E402
from fixtures import inventory_fixture as fx  # noqa: E402

DEPLOYER = "deployer@example.com"
BOOTSTRAP = "bootstrap@example.com"
SERVING = "erp_inv_serving"
APP_SCHEMA = "erpinv_app"
BASE_ENV = {
    "ERPINV_APP_NAME": "erpinv-test", "ERPINV_CATALOG": "test_catalog", "ERPINV_GOLD_SCHEMA": "erp_inv_gold",
    "ERPINV_SERVING_SCHEMA": SERVING, "ERPINV_APP_SCHEMA": APP_SCHEMA, "ERPINV_WAREHOUSE_ID": "wh-test",
    "ERPINV_LAKEBASE_PROJECT": "erpinv-test", "ERPINV_PLATFORM_ADMINS": f"{DEPLOYER},{BOOTSTRAP}",
    "ERPINV_DAILY_JOB_ID": "222", "ERPINV_SETUP_JOB_ID": "111", "ERPINV_ALLOW_MUTATIONS": "true",
    "ERPINV_REQUIRE_SECOND_APPROVER": "false", "ERPINV_CACHE_TTL_S": "0", "ERPINV_SKIP_STARTUP_CHECK": "1",
}
CLEAR_ENV = ("DATABRICKS_HOST", "DATABRICKS_TOKEN", "DATABRICKS_CLIENT_ID", "DATABRICKS_CLIENT_SECRET",
             "DATABRICKS_APP_PORT", "DATABRICKS_APP_NAME", "DATABRICKS_CONFIG_PROFILE", "DATABRICKS_WAREHOUSE_ID",
             "PGUSER", "PGHOST", "PGPORT", "PGDATABASE")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "live: hits the real workspace (Lakebase + warehouse); run with -m live")
    config.addinivalue_line("filterwarnings", "ignore:Using `httpx` with `starlette.testclient`")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if "live" in (config.option.markexpr or ""):
        return
    skip = pytest.mark.skip(reason="live test — run with -m live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


# ---------------------------------------------------------------------------------------------- session data

@pytest.fixture(scope="session")
def data() -> dict[str, list[dict]]:
    return fx.build()


@pytest.fixture(scope="session")
def snapshot_dir(tmp_path_factory, data) -> Path:
    from backend.core import catalog

    cols = {n: list(s.columns) for n, s in catalog.tables().items()}
    return fx.write_snapshot(tmp_path_factory.mktemp("snapshot"), data, cols)


@pytest.fixture(scope="session")
def warehouse_db(data) -> sqlite3.Connection:
    from backend.core import catalog

    db = sqlite3.connect(":memory:", check_same_thread=False)
    fx.sqlite_load(db, catalog.tables(), data)
    return db


def _pg_bin() -> Path | None:
    cands = [os.environ.get("ERPINV_TEST_PG_BIN"),
             str(Path(shutil.which("initdb")).parent) if shutil.which("initdb") else None,
             *[f"/opt/homebrew/opt/postgresql@{v}/bin" for v in (18, 17, 16, 15)],
             *[f"/usr/local/opt/postgresql@{v}/bin" for v in (18, 17, 16, 15)],
             *[f"/usr/lib/postgresql/{v}/bin" for v in (18, 17, 16, 15)]]
    for c in cands:
        if c and (Path(c) / "initdb").exists() and (Path(c) / "postgres").exists():
            return Path(c)
    return None


PG_BIN = _pg_bin()
needs_pg = pytest.mark.skipif(PG_BIN is None, reason="no local PostgreSQL binaries (set ERPINV_TEST_PG_BIN)")


@pytest.fixture(scope="session")
def pg_server():
    if PG_BIN is None:
        pytest.skip("no local PostgreSQL binaries")
    base = Path(tempfile.mkdtemp(prefix="erpinv-pg-"))
    datadir, sock = base / "data", base / "sock"
    sock.mkdir()
    subprocess.run([str(PG_BIN / "initdb"), "-D", str(datadir), "-U", "postgres", "-A", "trust", "--no-sync", "-E", "UTF8"],
                   check=True, capture_output=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([str(PG_BIN / "postgres"), "-D", str(datadir), "-k", str(sock), "-p", str(port),
                             "-c", "listen_addresses=", "-c", "fsync=off", "-c", "max_connections=80"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    import psycopg

    conninfo = f"host={sock} port={port} user=postgres dbname=postgres"
    for _ in range(150):
        try:
            psycopg.connect(conninfo, connect_timeout=1).close()
            break
        except psycopg.OperationalError:
            time.sleep(0.1)
    else:
        proc.terminate()
        pytest.skip("local PostgreSQL did not start")
    yield conninfo
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    shutil.rmtree(base, ignore_errors=True)


@pytest.fixture(scope="session")
def pg_loaded(pg_server, data) -> str:
    import psycopg

    from backend.core import catalog

    ddl = (ROOT / "model" / "lakebase_app.sql").read_text(encoding="utf-8")
    with psycopg.connect(pg_server, autocommit=True) as conn:
        fx.pg_load_serving(conn, SERVING, catalog.tables(), data)
        fx.pg_create_app_schema(conn, APP_SCHEMA, ddl)
    return pg_server


@pytest.fixture(scope="session")
def pg_pool(pg_loaded):
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(pg_loaded, kwargs={"autocommit": True}, min_size=1, max_size=12, timeout=5, open=True,
                          check=ConnectionPool.check_connection)
    yield pool
    pool.close()


# ---------------------------------------------------------------------------------------------- per-test env

class Env:
    """Handle on the fake world of one test."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, fake: FakeWorkspace, snapshot: Path) -> None:
        self.mp = monkeypatch
        self.fake = fake
        self.snapshot = snapshot
        self.pool: Any = None
        self.lakebase_up = False

    def install(self) -> None:
        """(Re)load settings and caches after an env change; keep the fake client and the store state."""
        from backend.core import admins, app_settings, appstore, config, reader
        from backend.governance import access
        from backend.routers import platform

        config.reset_settings()
        config._client = self.fake
        reader.reset()
        appstore.reset()
        admins.invalidate()
        app_settings.reset()
        access.clear_cache()
        platform.reset_probes()

    def setenv(self, **env: str) -> None:
        for k, v in env.items():
            if v is None:
                self.mp.delenv(k, raising=False)
            else:
                self.mp.setenv(k, v)
        self.install()

    def lakebase(self, up: bool) -> None:
        from backend.core.breakers import BREAKERS
        from backend.core.errors import StoreUnavailable

        self.lakebase_up = up
        BREAKERS["lakebase"].reset()
        from backend.core import admins, appstore, reader

        reader.invalidate()
        appstore.reset()
        admins.invalidate()

        def pool():
            if not self.lakebase_up or self.pool is None:
                raise StoreUnavailable("Lakebase unavailable: OperationalError: connection refused (test outage)")
            return self.pool

        from backend.core import lakebase

        self.mp.setattr(lakebase, "pool", pool)

    def warehouse(self, mode: str) -> None:
        from backend.core import reader
        from backend.core.breakers import BREAKERS

        self.fake.statement_execution.mode = mode
        BREAKERS["warehouse"].reset()
        reader.invalidate()

    def sql(self, query: str, params: Any = None) -> list[tuple]:
        with self.pool.connection() as conn:
            cur = conn.execute(query, params)
            return cur.fetchall() if cur.description else []


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, snapshot_dir, warehouse_db):
    if "live" in request.keywords:
        yield None
        return
    for k in list(os.environ):
        if k.startswith("ERPINV_") or k in CLEAR_ENV:
            monkeypatch.delenv(k, raising=False)
    for k, v in BASE_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("ERPINV_SNAPSHOT_DIR", str(snapshot_dir))
    monkeypatch.setenv("DATABRICKS_CONFIG_FILE", str(snapshot_dir / "no-databrickscfg"))   # never read a real profile
    from backend.core import catalog

    fake = FakeWorkspace(FakeStatementExecution(warehouse_db, catalog.column_types()))
    e = Env(monkeypatch, fake, snapshot_dir)
    e.install()
    e.lakebase(False)
    e.warehouse("down")
    yield e
    from backend.core import config, reader

    reader.reset()
    config.reset_settings()


@pytest.fixture
def stores(env: Env, pg_pool, data):
    """All three tiers up: Lakebase = local PostgreSQL (app schema re-seeded), warehouse = the SQLite fake."""
    with pg_pool.connection() as conn:
        fx.pg_seed_app(conn, APP_SCHEMA, data)
    env.pool = pg_pool
    env.lakebase(True)
    env.warehouse("up")
    return env


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    import app as app_module

    return TestClient(app_module.create_app())


def as_user(email: str) -> dict[str, str]:
    return {"X-Forwarded-Email": email}

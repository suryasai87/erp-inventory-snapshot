"""Units: the portable SQL dialect layer, value coercion, settings / identity, warehouse parameters, the Lakebase
credential + host resolution, and the snapshot engine."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend.core import sqlq
from backend.core.jsonutil import coerce, number


def _ref(t: str) -> str:
    return {"postgres": f'"s"."{t}"', "databricks": f"`c`.`g`.`{t}`", "sqlite": f'"{t}"'}[_ref.dialect]  # type: ignore[attr-defined]


@pytest.mark.parametrize("dialect,table,param", [("postgres", '"s"."fact"', "%(d)s"), ("databricks", "`c`.`g`.`fact`", ":d"),
                                                 ("sqlite", '"fact"', ":d")])
def test_render_per_dialect(dialect, table, param):
    _ref.dialect = dialect  # type: ignore[attr-defined]
    stmt, params = sqlq.render("SELECT COUNT(*) AS n FROM {fact} f WHERE f.snapshot_date = :d", {"d": dt.date(2026, 12, 9)},
                               dialect, _ref)
    assert stmt == f"SELECT COUNT(*) AS n FROM {table} f WHERE f.snapshot_date = {param}"
    assert params["d"] == ("2026-12-09" if dialect == "sqlite" else dt.date(2026, 12, 9))


def test_render_rejects_template_mistakes_and_doubles_percent_for_psycopg():
    _ref.dialect = "postgres"  # type: ignore[attr-defined]
    with pytest.raises(sqlq.SqlError):
        sqlq.render("SELECT 1 FROM {t} WHERE a = :a", {}, "postgres", _ref)
    with pytest.raises(sqlq.SqlError):
        sqlq.render("SELECT 1 FROM {t}", {"x": 1}, "postgres", _ref)
    stmt, _ = sqlq.render("SELECT '100%' AS p FROM {t}", None, "postgres", _ref)
    assert "100%%" in stmt


def test_where_builder_and_like_escaping():
    w = sqlq.Where().eq("f.a", 1).in_("f.b", ["x", "y"]).in_("f.c", []).like_any(["c.name"], "50%_off!")
    assert w.sql() == (" WHERE f.a = :w1 AND f.b IN (:w2_0, :w2_1) AND 1 = 0 AND "
                       "(LOWER(c.name) LIKE :w3 ESCAPE '!')")
    assert w.params == {"w1": 1, "w2_0": "x", "w2_1": "y", "w3": "%50!%!_off!!%"}
    for bad in ("f.a; DROP", "a b", "(select 1)", "f.a--"):
        with pytest.raises(sqlq.SqlError):
            sqlq.Where().eq(bad, 1)
    with pytest.raises(sqlq.SqlError):
        sqlq.order_by("x; drop", "asc", {"a": "f.a"}, [])
    with pytest.raises(sqlq.SqlError):
        sqlq.order_by("a", "sideways", {"a": "f.a"}, [])
    assert sqlq.order_by("a", "DESC", {"a": "f.a"}, ["f.a", "f.b"]) == " ORDER BY f.a DESC NULLS LAST, f.b ASC"


def test_portable_sql_runs_identically_on_sqlite(env):
    """LIKE escaping, NULLS LAST and || behave as on Postgres / Databricks SQL."""
    from backend.data import snapshot

    eng = snapshot.engine()
    rows = eng.query('SELECT c.customer_key || \'#\' || c.source_system AS k FROM "dim_customer" c '
                     "WHERE LOWER(c.customer_name) LIKE :p ESCAPE '!' ORDER BY c.global_customer_id ASC NULLS LAST, 1",
                     {"p": sqlq.like_pattern("NORTHLAKE")})
    assert [r["k"] for r in rows] == ["JDE_AMER|C1#JDE_AMER", "ORA_AMER|C1#ORA_AMER", "SAP_S4|C1#SAP_S4"]


def test_coercion_and_rounding_rules():
    assert number(Decimal("12.345678"), "on_hand_qty") == 12.3457
    assert number("1234.5678", "on_hand_value_usd") == 1234.57
    assert number(0.87654321, "nettable_pct") == 0.8765
    assert number(-0.00001, "nettable_qty") == 0.0 and str(number(-0.00001, "nettable_qty")) == "0.0"
    assert coerce("2026-12-09", "DATE") == "2026-12-09"
    assert coerce(dt.date(2026, 12, 9), "DATE") == "2026-12-09"
    assert coerce(dt.datetime(2026, 12, 9, 6, 30, tzinfo=dt.timezone.utc), "TIMESTAMP") == "2026-12-09T06:30:00Z"
    assert coerce("2026-12-09T06:30:00.000Z", "TIMESTAMP") == "2026-12-09T06:30:00Z"
    assert coerce(1, "BOOLEAN") is True and coerce("false", "BOOLEAN") is False
    assert coerce("17", "BIGINT") == 17 and coerce(Decimal("3"), "INT") == 3
    assert coerce('{"a": 1}', "JSON") == {"a": 1}


def test_settings_from_env(env):
    from backend.core.config import get_settings, parse_emails

    assert parse_emails(" A@x.com, b@y.org ,, a@x.com, none") == ("a@x.com", "b@y.org")
    env.setenv(ERPINV_PLATFORM_ADMINS="Lead@Example.com,", ERPINV_DAILY_JOB_ID="none", ERPINV_ALLOW_MUTATIONS="false",
               ERPINV_FORCE_TIER="bogus")
    s = get_settings()
    assert s.deployer == "lead@example.com" and s.platform_admins == ("lead@example.com",)
    assert s.daily_job_id is None and s.allow_mutations is False and s.force_tier is None
    assert s.endpoint_path == "projects/erpinv-test/branches/production/endpoints/primary"
    assert s.uc_table("dim_item") == "`test_catalog`.`erp_inv_gold`.`dim_item`"


def test_identity_header_dev_user_and_anonymous_on_apps(env):
    from backend.core.identity import actor_from_headers

    assert actor_from_headers({"x-forwarded-email": " Ana.Lead@Example.COM "}).email == "ana.lead@example.com"
    assert actor_from_headers({}).anonymous
    env.setenv(ERPINV_DEV_USER="dev@example.com")
    assert actor_from_headers({}).email == "dev@example.com"
    env.setenv(DATABRICKS_APP_NAME="erpinv-test")             # on Databricks Apps: never fall back to the dev user
    assert actor_from_headers({}).anonymous
    env.setenv(DATABRICKS_APP_NAME=None)


def test_warehouse_parameters_are_typed():
    from backend.core.warehouse import WarehouseError, _param

    assert (_param("d", dt.date(2026, 12, 9)).type, _param("d", dt.date(2026, 12, 9)).value) == ("DATE", "2026-12-09")
    assert _param("b", True).value == "true" and _param("b", True).type == "BOOLEAN"
    assert _param("n", 5).type == "BIGINT" and _param("s", "x'y").value == "x'y"
    with pytest.raises(WarehouseError):
        _param("l", [1, 2])


def test_lakebase_host_and_credential_come_from_the_postgres_api(env, monkeypatch):
    from backend.core import lakebase

    calls = {"get": [], "cred": 0}
    exp = SimpleNamespace(ToJsonString=lambda: (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1))
                          .strftime("%Y-%m-%dT%H:%M:%SZ"))

    def get_endpoint(name):
        calls["get"].append(name)
        return SimpleNamespace(status=SimpleNamespace(hosts=SimpleNamespace(host="ep-x.database.example.com")))

    def generate_database_credential(endpoint):
        calls["cred"] += 1
        return SimpleNamespace(token=f"tok-{calls['cred']}", expire_time=exp)

    env.fake.postgres = SimpleNamespace(get_endpoint=get_endpoint, generate_database_credential=generate_database_credential)
    monkeypatch.setattr(lakebase, "_fallback_hostaddr", lambda host: None)
    live = lakebase._Live()
    assert live.host() == "ep-x.database.example.com"
    assert calls["get"] == ["projects/erpinv-test/branches/production/endpoints/primary"]
    assert live.token() == "tok-1" and live.token() == "tok-1"          # cached until 5 min before expiry
    live._token_exp = 0                                                 # expired → refreshed
    assert live.token() == "tok-2"
    monkeypatch.setenv("DATABRICKS_CLIENT_ID", "11111111-2222-3333-4444-555555555555")
    info = live.conninfo()
    assert "user=11111111-2222-3333-4444-555555555555" in info and "sslmode=require" in info
    assert "dbname=databricks_postgres" in info and "statement_timeout" in info


def test_lakebase_host_falls_back_to_pghost(env, monkeypatch):
    from backend.core import lakebase

    def down(name):
        raise ConnectionError("postgres API unreachable")

    env.fake.postgres = SimpleNamespace(get_endpoint=down)
    monkeypatch.setattr(lakebase, "_fallback_hostaddr", lambda host: None)
    monkeypatch.setenv("PGHOST", "injected.database.example.com")
    assert lakebase._Live().host() == "injected.database.example.com"


def test_snapshot_engine_loads_the_shipped_format(env, data):
    from backend.data import snapshot

    eng = snapshot.engine()
    assert snapshot.available() and snapshot.latest_date() == "2026-12-09"
    assert eng.loaded["fact_inventory_snapshot_daily"] == len([r for r in data["fact_inventory_snapshot_daily"]
                                                               if r["snapshot_date"] == dt.date(2026, 12, 9)])
    assert eng.loaded["agg_inventory_daily"] == len(data["agg_inventory_daily"])
    assert eng.query('SELECT COUNT(*) AS n FROM "dim_date"')[0]["n"] == 0      # not shipped → empty table, no error
    assert snapshot.engine() is eng                                             # cached until a file changes

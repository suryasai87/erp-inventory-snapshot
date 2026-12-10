"""Reads degrade tier by tier and never answer 5xx: Lakebase down, warehouse down, both down, provisioning gaps,
circuit breakers, a broken view, a missing or corrupt snapshot."""
from __future__ import annotations

import gzip
import shutil

import pytest
from conftest import BOOTSTRAP, DEPLOYER, as_user, needs_pg
from fixtures import inventory_fixture as fx

READS = ["/api/overview", "/api/trend", "/api/snapshot", "/api/snapshot/export.csv",
         "/api/snapshot/row?source_system=SAP_S4&customer_key=SAP_S4%7CINTERNAL&item_key=SAP_S4%7CI1&category=FG",
         "/api/customers", "/api/customers/SAP_S4%7CC1", "/api/items", "/api/items/SAP_S4%7CI1", "/api/dq/audit",
         "/api/dq/checks", "/api/meta", "/api/rules", "/api/rules/requests", "/api/rules/history",
         "/api/platform/resources", "/api/data-model", "/api/health", "/api/me"]


@needs_pg
def test_lakebase_down_reads_come_from_the_warehouse(client, stores):
    stores.lakebase(False)
    b = client.get("/api/overview").json()
    assert b["source"]["tier"] == "warehouse"
    assert "Lakebase" in b["source"]["detail"] and "connection refused" in b["source"]["detail"]
    assert b["kpis"]["rows"] > 0
    assert stores.fake.statement_execution.statements, "the warehouse tier was not queried"


@needs_pg
def test_warehouse_down_too_reads_come_from_the_snapshot(client, stores):
    stores.lakebase(False)
    stores.warehouse("down")
    b = client.get("/api/overview").json()
    assert b["source"]["tier"] == "snapshot" and b["kpis"]["rows"] > 0
    assert "warehouse" in b["source"]["detail"]


@pytest.mark.parametrize("path", READS)
def test_no_read_ever_answers_5xx_with_every_store_down(client, path):
    r = client.get(path, headers=as_user(DEPLOYER))
    assert r.status_code == 200, (path, r.status_code, r.text[:300])
    if path.endswith(".csv"):
        assert r.headers["X-Erpinv-Source-Tier"] == "snapshot"
    elif path not in ("/api/health", "/api/me", "/api/platform/resources"):
        assert r.json()["source"]["tier"] in ("snapshot", "lakebase", "warehouse")


@pytest.mark.parametrize("path", READS)
def test_no_snapshot_shipped_still_answers_contract_shaped_empty(client, env, tmp_path, path):
    env.setenv(ERPINV_SNAPSHOT_DIR=str(tmp_path / "none"))
    r = client.get(path, headers=as_user(DEPLOYER))
    assert r.status_code == 200, (path, r.text[:300])
    if path == "/api/overview":
        b = r.json()
        assert b["kpis"]["rows"] == 0 and b["matrix"] == [] and "No shipped snapshot" in b["source"]["detail"]
    if path == "/api/health":
        assert r.json()["tiers"] == {"lakebase": False, "warehouse": False, "snapshot": False}


def test_corrupt_snapshot_file_degrades_to_empty(client, env, tmp_path):
    d = tmp_path / "snap"
    shutil.copytree(env.snapshot, d)
    with gzip.open(d / "fact_inventory_snapshot_daily.json.gz", "wt") as fh:
        fh.write("{not json")
    env.setenv(ERPINV_SNAPSHOT_DIR=str(d))
    r = client.get("/api/snapshot")
    assert r.status_code == 200 and r.json()["total"] == 0
    assert client.get("/api/trend").json()["series"], "the other snapshot tables must still answer"


@needs_pg
def test_serving_schema_not_provisioned_falls_through_without_opening_the_breaker(client, stores):
    from backend.core.breakers import BREAKERS

    stores.setenv(ERPINV_SERVING_SCHEMA="erp_inv_serving_missing")
    stores.lakebase(True)
    for _ in range(3):
        b = client.get("/api/overview").json()
        assert b["source"]["tier"] == "warehouse"
        assert "42P01" in b["source"]["detail"]
    assert BREAKERS["lakebase"].fails == 0 and not BREAKERS["lakebase"].is_open()


@needs_pg
def test_warehouse_table_missing_is_a_provisioning_gap_not_an_outage(client, stores):
    from backend.core.breakers import BREAKERS

    stores.lakebase(False)
    stores.warehouse("missing")
    for _ in range(3):
        b = client.get("/api/items").json()
        assert b["source"]["tier"] == "snapshot" and "not_found" in b["source"]["detail"]
    assert BREAKERS["warehouse"].fails == 0


@needs_pg
def test_circuit_breaker_skips_a_dead_lakebase_after_two_failures(client, stores, monkeypatch):
    from backend.core import lakebase
    from backend.core.breakers import BREAKERS
    from backend.core.errors import StoreUnavailable

    calls = {"n": 0}

    def dead_pool():
        calls["n"] += 1
        raise StoreUnavailable("Lakebase unavailable: OperationalError: timeout (test)")

    monkeypatch.setattr(lakebase, "pool", dead_pool)
    for _ in range(5):
        assert client.get("/api/overview").json()["source"]["tier"] == "warehouse"
    assert calls["n"] == 2, "after two failures the circuit must skip Lakebase without trying it"
    assert BREAKERS["lakebase"].is_open()
    assert "circuit open" in client.get("/api/items").json()["source"]["detail"]


@needs_pg
def test_lakebase_statement_timeout_counts_as_transient(client, stores, monkeypatch):
    import psycopg

    from backend.core import reader
    from backend.core.breakers import BREAKERS

    def boom(self, stmt, params):
        raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")

    monkeypatch.setattr(reader.LakebaseTier, "_execute", boom)
    b = client.get("/api/overview").json()
    assert b["source"]["tier"] == "warehouse" and "57014" in b["source"]["detail"]
    assert BREAKERS["lakebase"].fails == 1


def test_a_broken_view_answers_an_empty_contract_payload(client, monkeypatch):
    from backend.views import inventory

    def broken(*a, **k):
        raise KeyError("bug")

    monkeypatch.setattr(inventory, "overview", broken)
    r = client.get("/api/overview")
    assert r.status_code == 200
    b = r.json()
    assert b["kpis"]["rows"] == 0 and b["matrix"] == [] and "view unavailable" in b["source"]["detail"]


@needs_pg
def test_rules_and_admin_reads_degrade_when_lakebase_is_down(client, stores):
    stores.lakebase(False)
    r = client.get("/api/rules").json()
    assert r["store"] == "unavailable" and r["source"]["tier"] == "warehouse"
    assert r["rule_version"] == 1 and len(r["rules"]) == len(fx.SOURCES) * 2 * len(fx.STATUSES)
    assert set(r["rules"][0]) == {"source_system", "holding_type", "stock_status", "is_nettable", "rationale",
                                  "rule_version", "updated_by", "updated_at"}
    assert "read-only" in r["source"]["detail"] and r["pending"] == []
    a = client.get("/api/admin/admins", headers=as_user(DEPLOYER)).json()
    assert {x["email"] for x in a["admins"]} == {DEPLOYER, BOOTSTRAP} and a["store"] == "unavailable"
    assert client.get("/api/me", headers=as_user(BOOTSTRAP)).json()["is_admin"] is True
    h = client.get("/api/rules/history").json()
    assert [v["rule_version"] for v in h["versions"]] == [1] and h["store"] == "unavailable"

"""The ER payload (``GET /api/data-model``): every table of model/*.yml in exactly one domain, relationships that
reference real tables + columns, contract primary keys, and an architecture graph that connects."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from conftest import needs_pg

ROOT = Path(__file__).resolve().parents[2]


def _model() -> dict[str, dict[str, list[str]]]:
    """Independent read of the contracts: table → {"columns", "pk"} (bronze incl. landing columns)."""
    src = yaml.safe_load((ROOT / "model" / "sources.yml").read_text())
    wh = yaml.safe_load((ROOT / "model" / "warehouse.yml").read_text())
    landing = [c["name"] for c in src["landing_columns"]]
    out: dict[str, dict] = {}
    for name, t in src["tables"].items():
        cols = [c["name"] for c in t["columns"]] + ([] if t.get("no_landing_columns") else landing)
        out[name] = {"columns": cols, "pk": None, "layer": "bronze"}
    for name, t in wh["tables"].items():
        cols = t.get("columns") or wh["tables"][t["columns_from"]]["columns"]
        out[name] = {"columns": [c["name"] for c in cols], "pk": t["primary_key"], "layer": t["layer"]}
    for name, t in wh["lakebase_app_tables"].items():
        out[name] = {"columns": [c["name"] for c in t["columns"]], "pk": t["primary_key"], "layer": "lakebase"}
    return out


@pytest.fixture
def payload(client):
    r = client.get("/api/data-model")
    assert r.status_code == 200
    return r.json()


def test_every_table_in_exactly_one_domain(payload):
    model = _model()
    seen: dict[str, str] = {}
    for d in payload["domains"]:
        assert {"id", "label", "tables"} <= set(d)
        for t in d["tables"]:
            assert t not in seen, f"{t} is in {seen[t]} and {d['id']}"
            seen[t] = d["id"]
    assert set(seen) == set(model), set(seen) ^ set(model)
    assert {t["name"] for t in payload["tables"]} == set(model)
    ids = {d["id"] for d in payload["domains"]}
    assert {"erp_jde", "erp_oracle", "erp_sap", "conformed", "snapshot", "reference", "dq", "lakebase_app"} <= ids
    assert seen["fact_inventory_snapshot_daily"] == "snapshot" and seen["inv_position_daily"] == "conformed"
    assert seen["sap_mard"] == "erp_sap" and seen["jde_f41021"] == "erp_jde" and seen["ora_hz_parties"] == "erp_oracle"
    assert seen["ref_nettable_rule"] == "reference" and seen["dq_check_result"] == "dq"
    assert seen["rule_change_request"] == "lakebase_app"


def test_tables_carry_contract_columns_and_primary_keys(payload):
    model = _model()
    for t in payload["tables"]:
        assert {"name", "layer", "schema", "primary_key", "columns", "desc", "serve"} <= set(t)
        m = model[t["name"]]
        assert [c["name"] for c in t["columns"]] == m["columns"], t["name"]
        if m["pk"] is not None:
            assert t["primary_key"] == m["pk"], t["name"]
        assert set(t["primary_key"]) <= set(m["columns"]), t["name"]
        for c in t["columns"]:
            assert {"name", "type", "desc", "pk", "fk"} <= set(c)
            assert c["pk"] == (c["name"] in t["primary_key"])
    by = {t["name"]: t for t in payload["tables"]}
    assert by["fact_inventory_snapshot_daily"]["serve"] is True and by["dim_date"]["serve"] is False
    assert by["fact_inventory_snapshot_daily"]["schema"] == "erp_inv_gold"
    assert by["nettable_rule"]["schema"] == "erpinv_app" and by["nettable_rule"]["store"] == "lakebase"
    assert by["jde_f41021"]["primary_key"][:2] == ["_source_system", "_extract_date"]
    bronze = [t for t in payload["tables"] if t["layer"] == "bronze"]
    assert len(bronze) == len([n for n, m in model.items() if m["layer"] == "bronze"])
    assert {t["family"] for t in bronze} == {"JDE_E1", "ORACLE_EBS", "SAP_S4", "ALL"}
    assert by["extract_manifest"]["family"] == "ALL" and by["sap_mchb"]["family"] == "SAP_S4"
    assert all(t["family"] is None for t in payload["tables"] if t["layer"] != "bronze")


def test_relationships_reference_real_tables_and_columns(payload):
    model = _model()
    rels = payload["relationships"]
    assert len(rels) >= 60
    for r in rels:
        assert {"from_table", "from_columns", "to_table", "to_columns", "label"} <= set(r)
        for side in ("from", "to"):
            t = r[f"{side}_table"]
            assert t in model, r
            missing = [c for c in r[f"{side}_columns"] if c not in model[t]["columns"]]
            assert not missing, (r, missing)
        if r.get("kind") != "pivot":
            assert len(r["from_columns"]) == len(r["to_columns"]) > 0, r
    pairs = {(r["from_table"], r["to_table"]) for r in rels}
    for dim in ("dim_item", "dim_customer", "dim_erp_source", "dim_stock_status", "dim_date"):
        assert ("fact_inventory_snapshot_daily", dim) in pairs, dim
    assert ("inv_position_daily", "sap_mchb") in pairs and ("inv_position_daily", "jde_f41021") in pairs
    assert ("dim_item", "ref_item_category_map") in pairs
    for t in payload["tables"]:
        for c in t["columns"]:
            if c["fk"]:
                table, col = c["fk"].split(".")
                assert col in model[table]["columns"], c


def test_architecture_connects_the_erps_to_the_app(payload):
    arch = payload["architecture"]
    ids = {n["id"] for n in arch["nodes"]}
    assert len([n for n in arch["nodes"] if n["kind"] == "external" and n["zone"] == "outside"]) == 6
    for e in arch["edges"]:
        assert e["from"] in ids and e["to"] in ids, e
    nxt: dict[str, set] = {}
    for e in arch["edges"]:
        nxt.setdefault(e["from"], set()).add(e["to"])

    def reaches(a: str, b: str) -> bool:
        seen, todo = set(), [a]
        while todo:
            x = todo.pop()
            if x == b:
                return True
            if x not in seen:
                seen.add(x)
                todo += list(nxt.get(x, ()))
        return False

    assert all(reaches(f"erp_{s.lower()}", "app") for s in ("JDE_APAC", "JDE_AMER", "JDE_EMEA", "ORA_INTL", "ORA_AMER", "SAP_S4"))
    assert "lakebase_serving" in nxt["uc_gold"] and "app" in nxt["lakebase_serving"]
    assert reaches("app", "uc_gold") and "rules_sync" in nxt["lakebase_app"]


@needs_pg
def test_row_counts_come_from_lakebase_statistics_when_reachable(client, stores):
    stores.sql("ANALYZE")
    b = client.get("/api/data-model").json()
    assert b["source"]["tier"] == "lakebase"
    by = {t["name"]: t for t in b["tables"]}
    assert by["dim_stock_status"]["row_count"] == 10


def test_row_counts_fall_back_to_the_snapshot_manifest(payload):
    by = {t["name"]: t for t in payload["tables"]}
    assert payload["source"]["tier"] == "snapshot" and by["dim_stock_status"]["row_count"] == 10

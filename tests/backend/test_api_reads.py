"""Read API contract (contracts/api.md): shapes, values against the fixture, and identical answers from every tier."""
from __future__ import annotations

from decimal import Decimal

import pytest
from conftest import DEPLOYER, as_user, needs_pg
from fixtures import inventory_fixture as fx

LATEST = fx.LATEST.isoformat()
SOURCE_KEYS = {"tier", "detail", "as_of"}
KPI_KEYS = {"on_hand_value_usd", "nettable_value_usd", "non_nettable_value_usd", "nettable_pct", "on_hand_qty",
            "nettable_qty", "expiring_30d_qty", "customers", "items", "rows"}


def _fact(data, d=fx.LATEST, **eq):
    return [r for r in data["fact_inventory_snapshot_daily"] if r["snapshot_date"] == d
            and all(r[k] == v for k, v in eq.items())]


def _sum(rows, col) -> float:
    return float(sum((r[col] for r in rows), Decimal(0)))


def _check_source(body: dict, tier: str) -> None:
    assert set(body["source"]) >= SOURCE_KEYS, body["source"]
    assert body["source"]["tier"] == tier, body["source"]
    assert len(body["source"]["as_of"]) == 10


# ---------------------------------------------------------------------------------------------- shapes per endpoint

@needs_pg
def test_overview_contract_and_values(client, stores, data):
    r = client.get("/api/overview")
    assert r.status_code == 200
    b = r.json()
    _check_source(b, "lakebase")
    assert b["date"] == LATEST
    assert set(b["kpis"]) == KPI_KEYS
    rows = _fact(data)
    assert b["kpis"]["on_hand_value_usd"] == pytest.approx(_sum(rows, "on_hand_value_usd"), abs=0.005)
    assert b["kpis"]["nettable_qty"] == pytest.approx(_sum(rows, "nettable_qty"), abs=1e-4)
    assert b["kpis"]["expiring_30d_qty"] == pytest.approx(_sum(rows, "expiring_30d_qty"), abs=1e-4)
    assert b["kpis"]["rows"] == len(rows)
    assert b["kpis"]["items"] == len({r["item_key"] for r in rows})
    assert b["kpis"]["customers"] == len({r["customer_key"] for r in rows if r["holding_type"] != "INTERNAL"})
    ratio = _sum(rows, "nettable_value_usd") / _sum(rows, "on_hand_value_usd")
    assert 0 < b["kpis"]["nettable_pct"] < 1                          # a 0–1 ratio everywhere
    assert b["kpis"]["nettable_pct"] == pytest.approx(round(ratio, 4), abs=1e-4)
    assert all(0 <= x["nettable_pct"] <= 1 for x in b["matrix"] if x["nettable_pct"] is not None)
    m = b["matrix"]
    assert {(x["source_system"], x["category"]) for x in m} == {(r["source_system"], r["inventory_category"]) for r in rows}
    assert set(m[0]) == {"source_system", "category", "on_hand_qty", "nettable_qty", "on_hand_value_usd",
                         "nettable_value_usd", "nettable_pct"}
    assert [x["source_system"] for x in m][:1] == ["JDE_APAC"]          # ordered by dim_erp_source.sort_order
    st = {x["stock_status"]: x for x in b["by_status"]}
    assert set(st) == {s[0] for s in fx.STATUSES}
    assert set(b["by_status"][0]) == {"stock_status", "label", "qty", "value_usd_est"}
    assert st["QUALITY_INSPECTION"]["qty"] == pytest.approx(_sum(rows, "quality_inspection_qty"), abs=1e-4)
    assert sum(x["qty"] for x in b["by_status"]) == pytest.approx(_sum(rows, "on_hand_qty"), abs=1e-3)
    assert {x["holding_type"] for x in b["by_holding"]} == {"CUSTOMER_CONSIGNMENT", "INTERNAL"}
    assert set(b["by_holding"][0]) == {"holding_type", "on_hand_value_usd", "nettable_value_usd"}
    assert {x["source_system"] for x in b["freshness"]} == set(fx.SOURCES)
    assert set(b["freshness"][0]) == {"source_system", "status", "effective_extract_date"}


@needs_pg
def test_overview_filters_and_carried_forward_day(client, stores, data):
    b = client.get("/api/overview", params={"date": fx.D2.isoformat(), "source_system": "JDE_AMER,SAP_S4",
                                             "category": "FG"}).json()
    rows = [r for r in _fact(data, fx.D2) if r["source_system"] in ("JDE_AMER", "SAP_S4") and r["inventory_category"] == "FG"]
    assert b["kpis"]["on_hand_qty"] == pytest.approx(_sum(rows, "on_hand_qty"), abs=1e-4)
    assert {x["source_system"] for x in b["matrix"]} == {"JDE_AMER", "SAP_S4"}
    fr = {x["source_system"]: x for x in b["freshness"]}
    assert fr["JDE_AMER"]["status"] == "CARRIED_FORWARD" and fr["JDE_AMER"]["effective_extract_date"] == fx.D1.isoformat()


@needs_pg
def test_trend_series_and_by_source(client, stores, data):
    b = client.get("/api/trend").json()
    _check_source(b, "lakebase")
    assert [s["date"] for s in b["series"]] == [d.isoformat() for d in fx.DATES]
    assert set(b["series"][0]) == {"date", "on_hand_qty", "nettable_qty", "on_hand_value_usd", "nettable_value_usd",
                                   "non_nettable_value_usd", "carried_forward"}
    by_date = {s["date"]: s for s in b["series"]}
    assert by_date[fx.D2.isoformat()]["carried_forward"] is True
    assert by_date[LATEST]["carried_forward"] is False
    assert by_date[LATEST]["on_hand_value_usd"] == pytest.approx(_sum(_fact(data), "on_hand_value_usd"), abs=0.01)
    assert set(b["by_source"][0]) == {"date", "source_system", "on_hand_value_usd", "nettable_value_usd"}
    assert len(b["by_source"]) == len(fx.DATES) * len(fx.SOURCES)
    one = client.get("/api/trend", params={"from": LATEST, "to": LATEST, "holding": "INTERNAL", "category": "RM"}).json()
    rows = [r for r in _fact(data) if r["holding_type"] == "INTERNAL" and r["inventory_category"] == "RM"]
    assert [s["date"] for s in one["series"]] == [LATEST]
    assert one["series"][0]["on_hand_qty"] == pytest.approx(_sum(rows, "on_hand_qty"), abs=1e-4)


@needs_pg
def test_snapshot_grid_contract_paging_and_filters(client, stores, data):
    b = client.get("/api/snapshot", params={"page_size": 5}).json()
    _check_source(b, "lakebase")
    rows = _fact(data)
    assert b["total"] == len(rows) and b["page"] == 1 and b["page_size"] == 5 and len(b["rows"]) == 5
    assert set(b["totals"]) == {"on_hand_qty", "nettable_qty", "non_nettable_qty", "on_hand_value_usd", "nettable_value_usd"}
    assert b["totals"]["non_nettable_qty"] == pytest.approx(_sum(rows, "non_nettable_qty"), abs=1e-4)
    from backend.core import catalog

    expected_cols = set(catalog.fact_columns()) | {"customer_name", "item_number", "item_description", "franchise",
                                                   "source_name"}
    assert set(b["rows"][0]) == expected_cols
    vals = [x["on_hand_value_usd"] for x in b["rows"]]
    assert vals == sorted(vals, reverse=True)                        # default sort: on_hand_value_usd desc
    page2 = client.get("/api/snapshot", params={"page_size": 5, "page": 2}).json()
    keys1 = {(x["source_system"], x["customer_key"], x["item_key"], x["inventory_category"]) for x in b["rows"]}
    keys2 = {(x["source_system"], x["customer_key"], x["item_key"], x["inventory_category"]) for x in page2["rows"]}
    assert not keys1 & keys2
    big = client.get("/api/snapshot", params={"page_size": 100000}).json()
    assert big["page_size"] == 500                                   # clamped to the max
    # filters: customer by text, item by key, holding, non-nettable only
    nl = client.get("/api/snapshot", params={"customer": "northlake"}).json()
    assert nl["total"] == len([r for r in rows if r["global_customer_id"] == fx.NORTHLAKE])
    assert {x["customer_name"] for x in nl["rows"]} == {"Northlake Health System"}
    it = client.get("/api/snapshot", params={"item": "SAP_S4|I3"}).json()
    assert {x["item_key"] for x in it["rows"]} == {"SAP_S4|I3"}
    nn = client.get("/api/snapshot", params={"non_nettable_only": "true", "holding": "CUSTOMER_CONSIGNMENT"}).json()
    assert nn["total"] == len([r for r in rows if r["non_nettable_qty"] != 0 and r["holding_type"] != "INTERNAL"])
    asc = client.get("/api/snapshot", params={"sort": "customer_name", "dir": "asc", "page_size": 500}).json()
    names = [x["customer_name"] for x in asc["rows"]]
    assert names == sorted(names)


@needs_pg
def test_snapshot_row_drilldown_with_lots_history_and_rule_nettability(client, stores, data):
    key = {"source_system": "SAP_S4", "customer_key": "SAP_S4|INTERNAL", "item_key": "SAP_S4|I3", "category": "RM"}
    b = client.get("/api/snapshot/row", params=key).json()
    _check_source(b, "lakebase")
    fact = _fact(data, source_system="SAP_S4", customer_key="SAP_S4|INTERNAL", item_key="SAP_S4|I3")[0]
    assert b["row"]["on_hand_qty"] == pytest.approx(float(fact["on_hand_qty"]))
    assert b["row"]["customer_name"] == "Company-held (internal)"
    sb = {x["stock_status"]: x for x in b["status_breakdown"]}
    assert set(b["status_breakdown"][0]) == {"stock_status", "label", "qty", "is_nettable"}
    assert sb["AVAILABLE"]["is_nettable"] is True and sb["NON_NETTABLE_LOCATION"]["is_nettable"] is False
    assert sb["NON_NETTABLE_LOCATION"]["qty"] == 50.0
    assert [h["date"] for h in b["history"]] == [d.isoformat() for d in fx.DATES]
    lots = b["lots"]
    pos = [p for p in data["inv_position_latest"] if p["item_key"] == "SAP_S4|I3" and p["customer_key"] == "SAP_S4|INTERNAL"]
    assert len(lots) == len(pos)
    assert set(lots[0]) == {"org_code", "location_code", "lot_number", "lot_expiry_date", "stock_status",
                            "source_status_code", "qty", "value_usd"}
    assert sum(x["qty"] for x in lots) == pytest.approx(float(fact["on_hand_qty"]))
    assert "inv_position_latest" in b["lots_note"]
    old = client.get("/api/snapshot/row", params={**key, "date": fx.D1.isoformat()}).json()
    assert old["row"] is not None and old["lots"] == [] and "latest snapshot date only" in old["lots_note"]


@needs_pg
def test_customers_list_and_detail_with_cross_erp_siblings(client, stores, data):
    b = client.get("/api/customers").json()
    _check_source(b, "lakebase")
    rows = _fact(data)
    consignment = {r["customer_key"] for r in rows if r["holding_type"] != "INTERNAL"}
    assert b["total"] == len(consignment)
    assert set(b["rows"][0]) == {"customer_key", "customer_name", "source_system", "global_customer_id",
                                 "global_customer_name", "country", "customer_type", "items", "on_hand_qty",
                                 "nettable_qty", "on_hand_value_usd", "nettable_value_usd", "expiring_30d_qty",
                                 "expired_qty"}
    assert all(not x["customer_key"].endswith("|INTERNAL") for x in b["rows"])
    with_internal = client.get("/api/customers", params={"include_internal": "true"}).json()
    assert with_internal["total"] == len({r["customer_key"] for r in rows})
    q = client.get("/api/customers", params={"q": "GC-00001"}).json()
    assert {x["customer_key"] for x in q["rows"]} == {"ORA_AMER|C1", "JDE_AMER|C1", "SAP_S4|C1"}
    d = client.get("/api/customers/JDE_AMER|C1").json()
    _check_source(d, "lakebase")
    assert d["customer"]["global_customer_id"] == fx.NORTHLAKE
    assert {x["customer_key"] for x in d["siblings"]} == {"ORA_AMER|C1", "SAP_S4|C1"}
    assert set(d["siblings"][0]) >= {"customer_key", "customer_name", "source_system", "on_hand_qty", "nettable_qty",
                                     "on_hand_value_usd", "nettable_value_usd"}
    mine = _fact(data, customer_key="JDE_AMER|C1")
    assert d["kpis"]["on_hand_qty"] == pytest.approx(_sum(mine, "on_hand_qty"))
    assert {"on_hand_value_usd", "nettable_value_usd", "on_hand_qty", "nettable_qty", "expiring_30d_qty",
            "expired_qty", "customers"} <= set(d["kpis"])
    assert 0 <= d["kpis"]["nettable_pct"] <= 1
    from backend.core import catalog

    assert len(d["items"]) == len(mine)
    assert set(d["items"][0]) >= set(catalog.fact_columns()) | {"customer_name", "item_number", "item_description"}
    assert {x["customer_name"] for x in d["items"]} == {"Northlake Health System"}
    assert set(d["siblings"][0]) >= {"customer_key", "customer_name", "source_system", "on_hand_value_usd",
                                     "nettable_value_usd", "global_customer_id"}
    internal = client.get("/api/customers/JDE_AMER|INTERNAL").json()
    assert internal["siblings"] == []
    missing = client.get("/api/customers/NOPE|X").json()
    assert missing["customer"] is None and "not in dim_customer" in missing["source"]["detail"]


@needs_pg
def test_items_list_and_detail_with_global_rollup(client, stores, data):
    b = client.get("/api/items", params={"category": "FG", "source_system": "ORA_AMER"}).json()
    _check_source(b, "lakebase")
    assert {x["item_key"] for x in b["rows"]} == {"ORA_AMER|I1", "ORA_AMER|I2"}
    assert set(b["rows"][0]) == {"item_key", "item_number", "item_description", "source_system", "inventory_category",
                                 "franchise", "global_item_id", "customers", "on_hand_qty", "nettable_qty",
                                 "on_hand_value_usd", "nettable_value_usd"}
    i1 = next(x for x in b["rows"] if x["item_key"] == "ORA_AMER|I1")
    assert i1["customers"] == 2                                      # C1 + UNRESOLVED (INTERNAL excluded)
    d = client.get("/api/items/ORA_AMER|I1").json()
    _check_source(d, "lakebase")
    assert d["item"]["global_item_id"] == "GI-10001"
    assert {g["source_system"] for g in d["global"]} == set(fx.SOURCES)
    assert set(d["global"][0]) == {"source_system", "item_key", "item_number", "on_hand_qty", "nettable_qty",
                                   "on_hand_value_usd"}
    mine = _fact(data, item_key="ORA_AMER|I1")
    assert {x["inventory_category"] for x in d["by_customer"]} == {"FG", "WIP"}   # FG stock + WIP on open orders
    from backend.core import catalog

    assert set(d["by_customer"][0]) >= set(catalog.fact_columns()) | {"customer_name", "item_number", "item_description"}
    assert {"on_hand_value_usd", "nettable_value_usd", "on_hand_qty", "nettable_qty", "expiring_30d_qty",
            "expired_qty", "customers"} <= set(d["kpis"])
    assert d["kpis"]["customers"] == 2                     # consignment holders: C1 + UNRESOLVED
    assert d["kpis"]["on_hand_qty"] == pytest.approx(_sum(mine, "on_hand_qty"))
    assert [h["date"] for h in d["history"]] == [x.isoformat() for x in fx.DATES]


@needs_pg
def test_dq_audit_and_checks(client, stores, data):
    a = client.get("/api/dq/audit").json()
    _check_source(a, "lakebase")
    assert len(a["rows"]) == len(data["snapshot_load_audit"])
    assert a["rows"][0]["snapshot_date"] == LATEST                  # newest first
    c = client.get("/api/dq/checks").json()
    latest = [r for r in data["dq_check_result"] if r["snapshot_date"] == fx.LATEST]
    assert len(c["rows"]) == len(latest)
    assert c["summary"] == {"pass": sum(r["status"] == "PASS" for r in latest),
                            "warn": sum(r["status"] == "WARN" for r in latest),
                            "fail": sum(r["status"] == "FAIL" for r in latest)}
    assert c["rows"][0]["status"] == "FAIL"                         # failures first


@needs_pg
def test_meta_platform_me_health(client, stores):
    m = client.get("/api/meta").json()
    _check_source(m, "lakebase")
    assert m["latest_date"] == LATEST and m["dates"][0] == LATEST and len(m["dates"]) == 3
    assert [s["source_system"] for s in m["sources"]] == list(fx.SOURCES)
    assert set(m["sources"][0]) == {"source_system", "source_name", "platform", "release", "region",
                                    "latest_extract_date", "sort_order"}
    assert m["categories"] == ["FG", "RM", "WIP"] and m["holding_types"] == ["CUSTOMER_CONSIGNMENT", "INTERNAL"]
    assert set(m["stock_statuses"][0]) == {"stock_status", "precedence", "label", "fact_column"}
    assert m["rule_version"] == 1 and m["rule_store"] == "lakebase"
    me = client.get("/api/me", headers=as_user(DEPLOYER)).json()
    assert me["email"] == DEPLOYER and me["is_admin"] is True and me["admin_source"] == "deployer"
    other = client.get("/api/me", headers=as_user("someone@example.com")).json()
    assert other["is_admin"] is False and other["admin_source"] is None
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and set(h["tiers"]) == {"lakebase", "warehouse", "snapshot"}
    assert h["tiers"]["lakebase"] is True and h["tiers"]["snapshot"] is True and h["app_store"]["ok"] is True
    res = client.get("/api/platform/resources").json()
    assert res["note"] == "Opening a link uses your own permissions."
    titles = [g["title"] for g in res["groups"]]
    assert any("Lakebase" in t for t in titles) and any("Jobs" in t for t in titles)
    for g in res["groups"]:
        for link in g["links"]:
            assert {"label", "url", "kind"} <= set(link) and link["url"].startswith("https://example.cloud.databricks.com/")
    jobs = next(g for g in res["groups"] if g["title"] == "Jobs")
    assert {x["url"] for x in jobs["links"]} == {"https://example.cloud.databricks.com/jobs/222",
                                                  "https://example.cloud.databricks.com/jobs/111"}
    mv = [x for g in res["groups"] for x in g["links"] if x["kind"] == "metric_view"]
    assert mv and mv[0]["url"].endswith("/explore/data/test_catalog/erp_inv_gold/mv_inventory_snapshot")


# ---------------------------------------------------------------------------------------------- every tier agrees

TIER_EQUAL = [
    ("/api/overview", {}), ("/api/overview", {"source_system": "ORA_AMER,SAP_S4"}), ("/api/trend", {}),
    ("/api/snapshot", {"page_size": 500}), ("/api/snapshot", {"customer": "riverbend", "sort": "item_number", "dir": "asc"}),
    ("/api/customers", {}), ("/api/customers/SAP_S4|C1", {}), ("/api/items", {"q": "hip"}),
    ("/api/dq/audit", {}), ("/api/dq/checks", {}),
    ("/api/snapshot/row", {"source_system": "ORA_AMER", "customer_key": "ORA_AMER|C1", "item_key": "ORA_AMER|I1",
                           "category": "FG"}),
    ("/api/items/JDE_EMEA|I1", {}),
]
SNAPSHOT_DIFFERS = {"history"}         # the shipped fact holds the latest date only


def _strip(body: dict, drop: set[str]) -> dict:
    return {k: v for k, v in body.items() if k != "source" and k not in drop}


@needs_pg
@pytest.mark.parametrize("path,params", TIER_EQUAL)
def test_lakebase_warehouse_and_snapshot_answer_identically(client, stores, path, params):
    lb = client.get(path, params=params).json()
    assert lb["source"]["tier"] == "lakebase", lb["source"]
    stores.lakebase(False)
    wh = client.get(path, params=params).json()
    assert wh["source"]["tier"] == "warehouse", wh["source"]
    assert _strip(wh, set()) == _strip(lb, set())
    stores.warehouse("down")
    sn = client.get(path, params=params).json()
    assert sn["source"]["tier"] == "snapshot", sn["source"]
    assert _strip(sn, SNAPSHOT_DIFFERS) == _strip(lb, SNAPSHOT_DIFFERS)


def test_snapshot_tier_alone_serves_every_read(client):
    """No Lakebase, no warehouse: the shipped snapshot answers everything with the latest date."""
    for path in ("/api/overview", "/api/trend", "/api/snapshot", "/api/customers", "/api/items", "/api/dq/audit",
                 "/api/dq/checks", "/api/meta", "/api/rules", "/api/rules/history", "/api/customers/SAP_S4|C1",
                 "/api/items/SAP_S4|I1"):
        r = client.get(path)
        assert r.status_code == 200, (path, r.text)
        b = r.json()
        assert b["source"]["tier"] == "snapshot", (path, b["source"])
        assert b["source"]["as_of"] == LATEST, (path, b["source"])
    o = client.get("/api/overview").json()
    assert o["date"] == LATEST and o["kpis"]["rows"] > 0
    m = client.get("/api/meta").json()
    assert m["fact_dates"] == [LATEST] and len(m["dates"]) == 3 and m["rule_store"] == "unavailable"
    assert m["rule_version"] == 1


def test_snapshot_tier_date_outside_coverage_is_empty_with_detail(client):
    b = client.get("/api/snapshot", params={"date": fx.D1.isoformat()}).json()
    assert b["source"]["tier"] == "snapshot" and b["total"] == 0 and b["rows"] == []
    assert "outside the shipped snapshot" in b["source"]["detail"]
    o = client.get("/api/overview", params={"date": "2026-10-01"}).json()
    assert o["kpis"]["rows"] == 0 and "outside the shipped snapshot" in o["source"]["detail"]


def test_malformed_read_params_answer_400_not_500(client):
    for path, params in [("/api/overview", {"date": "12/09/2026"}), ("/api/overview", {"source_system": "ACME"}),
                         ("/api/snapshot", {"category": "XX"}), ("/api/snapshot", {"page": "0"}),
                         ("/api/snapshot", {"page": "abc"}), ("/api/trend", {"from": "2026-12-09", "to": "2026-12-01"}),
                         ("/api/snapshot/row", {"source_system": "SAP_S4"}), ("/api/snapshot", {"dir": "sideways"}),
                         ("/api/rules/requests", {"status": "MAYBE"})]:
        r = client.get(path, params=params)
        assert r.status_code == 400, (path, params, r.text)
        assert set(r.json()["error"]) >= {"code", "message"}

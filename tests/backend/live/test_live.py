"""Live integration (``-m live``): the same read endpoints against the real Lakebase serving schema and the SQL
warehouse, plus a governed-rules round trip on the real ``erpinv_app`` tables — as YOUR CLI user.

    ERPINV_PROFILE=DEFAULT scripts/test_backend.sh -m live tests/backend/live -s

Workspace defaults below are for live runs only (override with ERPINV_* env). The round trip only ever creates
proposals whose reason starts with ``[live-test]`` and REJECTS them (never approves): audit rows are never deleted.
Laptop → Lakebase can time out (IP ACL / VPN egress flaps): reads retry once.
"""
from __future__ import annotations

import os
import time

import pytest

pytestmark = pytest.mark.live

LIVE_ENV = {"ERPINV_PROFILE": "DEFAULT", "ERPINV_CATALOG": "main", "ERPINV_GOLD_SCHEMA": "erp_inv_gold",
            "ERPINV_SERVING_SCHEMA": "erp_inv_serving", "ERPINV_APP_SCHEMA": "erpinv_app",
            "ERPINV_WAREHOUSE_ID": "<warehouse-id>", "ERPINV_LAKEBASE_PROJECT": "erp-inventory-snapshot",
            "ERPINV_APP_NAME": "erp-inventory-snapshot", "ERPINV_CACHE_TTL_S": "0", "ERPINV_SKIP_STARTUP_CHECK": "1"}
READS = ["/api/meta", "/api/overview", "/api/trend", "/api/snapshot?page_size=100", "/api/customers", "/api/items",
         "/api/dq/audit", "/api/dq/checks", "/api/rules", "/api/rules/history"]
TIMINGS: dict[str, float] = {}


@pytest.fixture(scope="module")
def live():
    for k, v in LIVE_ENV.items():
        os.environ.setdefault(k, v)
    from backend.core import config, reader

    config.reset_settings()
    reader.reset()
    me = config.workspace_client().current_user.me().user_name.lower()
    os.environ.setdefault("ERPINV_PLATFORM_ADMINS", me)
    os.environ.setdefault("ERPINV_DEV_USER", me)
    config.reset_settings()
    from fastapi.testclient import TestClient

    import app as app_module

    yield TestClient(app_module.create_app()), me
    config.reset_settings()


def _get(client, path, headers=None, tier: str | None = None):
    from backend.core import reader

    for attempt in range(3):
        reader.reset()
        t0 = time.perf_counter()
        r = client.get(path, headers=headers)
        ms = (time.perf_counter() - t0) * 1000
        assert r.status_code == 200, (path, r.text[:300])
        b = r.json()
        if tier is None or b.get("source", {}).get("tier") == tier or attempt == 2:
            return b, ms
        time.sleep(3)
    raise AssertionError("unreachable")


@pytest.mark.parametrize("path", READS)
def test_reads_are_served_by_lakebase(live, path):
    client, me = live
    b, ms = _get(client, path, {"X-Forwarded-Email": me}, tier="lakebase")
    TIMINGS[path] = ms
    print(f"\n{path}: tier={b['source']['tier']} as_of={b['source']['as_of']} {ms:.0f} ms")
    if path != "/api/rules/history":
        assert b["source"]["tier"] == "lakebase", b["source"]
    if path == "/api/overview":
        assert b["kpis"]["rows"] > 0 and 0 < b["kpis"]["nettable_pct"] <= 1


def test_detail_endpoints_on_real_keys(live):
    client, me = live
    snap, _ = _get(client, "/api/snapshot?page_size=1&sort=on_hand_value_usd&dir=desc", tier="lakebase")
    row = snap["rows"][0]
    q = (f"/api/snapshot/row?source_system={row['source_system']}&customer_key={row['customer_key'].replace('|', '%7C')}"
         f"&item_key={row['item_key'].replace('|', '%7C')}&category={row['inventory_category']}")
    detail, ms = _get(client, q, tier="lakebase")
    print(f"\n/api/snapshot/row: tier={detail['source']['tier']} lots={len(detail['lots'])} {ms:.0f} ms")
    assert detail["row"]["on_hand_qty"] == row["on_hand_qty"] and detail["lots"]
    assert sum(x["qty"] for x in detail["lots"]) == pytest.approx(row["on_hand_qty"], abs=1e-3)
    cust, _ = _get(client, "/api/customers/" + row["customer_key"].replace("|", "%7C"), tier="lakebase")
    item, _ = _get(client, "/api/items/" + row["item_key"].replace("|", "%7C"), tier="lakebase")
    assert cust["customer"] and item["item"] and item["history"]


def test_warehouse_tier_agrees_with_lakebase(live):
    client, _ = live
    from backend.core import config

    lb, _ = _get(client, "/api/overview", tier="lakebase")
    os.environ["ERPINV_FORCE_TIER"] = "warehouse"
    config.reset_settings()
    try:
        wh, ms = _get(client, "/api/overview", tier="warehouse")
    finally:
        os.environ.pop("ERPINV_FORCE_TIER", None)
        config.reset_settings()
    print(f"\n/api/overview on the warehouse: {ms:.0f} ms")
    assert wh["source"]["tier"] == "warehouse"
    assert wh["kpis"] == lb["kpis"] and wh["date"] == lb["date"]


CANDIDATES = [("SAP_S4", "INTERNAL", "QUALITY_INSPECTION"), ("JDE_APAC", "INTERNAL", "QUALITY_INSPECTION"),
              ("ORA_INTL", "INTERNAL", "HOLD"), ("JDE_EMEA", "INTERNAL", "IN_TRANSIT")]


def test_rules_round_trip_on_the_real_app_schema(live):
    """Propose ([live-test] reason) → exact impact vs the warehouse fact → preview → reject. Never approves."""
    client, me = live
    h = {"X-Forwarded-Email": me}
    rules, _ = _get(client, "/api/rules", h)
    assert rules["store"] == "lakebase", rules["source"]
    pending = {(p["source_system"], p["holding_type"], p["stock_status"]) for p in rules["pending"]}
    current = {(r["source_system"], r["holding_type"], r["stock_status"]): r["is_nettable"] for r in rules["rules"]}
    key = next(k for k in CANDIDATES if k not in pending and k in current)
    body = {"source_system": key[0], "holding_type": key[1], "stock_status": key[2],
            "proposed_is_nettable": not current[key],
            "reason": f"[live-test] backend round trip {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}"}
    r = client.post("/api/rules/requests", json=body, headers=h)
    assert r.status_code == 201, r.text
    req, impact = r.json()["request"], r.json()["impact"]
    print(f"\ncreated request #{req['request_id']} {key} → impact Δqty={impact['delta_nettable_qty']} "
          f"Δusd={impact['delta_nettable_value_usd']} rows={impact['affected_rows']} (tier {impact['source']['tier']})")
    from backend.core import warehouse
    from backend.core.config import get_settings

    s = get_settings()
    col = {"QUALITY_INSPECTION": "quality_inspection_qty", "HOLD": "hold_qty", "IN_TRANSIT": "in_transit_qty"}[key[2]]
    fact = warehouse.query(f"SELECT COALESCE(SUM({col}), 0) AS q FROM {s.uc_table('fact_inventory_snapshot_daily')} "
                           "WHERE snapshot_date = :d AND source_system = :s AND holding_type = :h",
                           {"d": __import__("datetime").date.fromisoformat(impact["snapshot_date"]), "s": key[0],
                            "h": key[1]})[0]["q"]
    sign = 1 if body["proposed_is_nettable"] else -1
    assert impact["delta_nettable_qty"] == pytest.approx(sign * float(fact), abs=1e-3), "impact must equal the fact"
    prev, _ = _get(client, f"/api/rules/requests/{req['request_id']}/preview", h)
    assert prev["impact"]["delta_nettable_qty"] == impact["delta_nettable_qty"]
    dup = client.post("/api/rules/requests", json=body, headers=h)
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "duplicate_pending"
    rej = client.post(f"/api/rules/requests/{req['request_id']}/reject",
                      json={"comment": "[live-test] automated backend test — rejected by design"}, headers=h)
    assert rej.status_code == 200 and rej.json()["request"]["status"] == "REJECTED"
    audit = client.get("/api/admin/audit", params={"limit": 20}, headers=h).json()["rows"]
    mine = [a for a in audit if a["target"] == f"rule_change_request:{req['request_id']}"]
    assert {a["action"] for a in mine} == {"rule.request", "rule.reject"}
    print(f"rejected request #{req['request_id']}; audit events {[a['event_id'] for a in mine]}")

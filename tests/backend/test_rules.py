"""Governed nettable rules against a real PostgreSQL (model/lakebase_app.sql): propose with an exact impact preview →
approve bumps the version in one transaction; stale on version drift; duplicate pending; second approver; reject;
withdraw; history; audit."""
from __future__ import annotations

import threading
from decimal import Decimal

import pytest
from conftest import APP_SCHEMA, BOOTSTRAP, DEPLOYER, as_user, needs_pg
from fixtures import inventory_fixture as fx

pytestmark = needs_pg
USER = "ana.lead@example.com"
QI = {"source_system": "SAP_S4", "holding_type": "INTERNAL", "stock_status": "QUALITY_INSPECTION"}


def propose(client, key=QI, nettable=True, who=USER, reason="QI stock is released within two days at this plant"):
    return client.post("/api/rules/requests", json={**key, "proposed_is_nettable": nettable, "reason": reason},
                       headers=as_user(who))


def create(client, *a, **k) -> dict:
    r = propose(client, *a, **k)
    assert r.status_code == 201, r.text
    return r.json()["request"]


def audit_actions(stores) -> list[tuple]:
    return stores.sql(f'SELECT action, actor, target FROM "{APP_SCHEMA}".audit_event ORDER BY event_id')


def _expected_qi(data):
    pos = [p for p in data["inv_position_latest"] if p["source_system"] == "SAP_S4" and p["holding_type"] == "INTERNAL"
           and p["stock_status"] == "QUALITY_INSPECTION"]
    fact = [f for f in data["fact_inventory_snapshot_daily"] if f["snapshot_date"] == fx.LATEST
            and f["source_system"] == "SAP_S4" and f["holding_type"] == "INTERNAL"]
    return pos, fact


def test_request_records_an_exact_impact_preview(client, stores, data):
    r = propose(client)
    assert r.status_code == 201, r.text
    assert set(r.json()) == {"request", "impact"}
    req = r.json()["request"]
    assert r.json()["impact"] == req["impact_json"] == req["impact"]
    assert req["status"] == "PENDING" and req["base_rule_version"] == 1 and req["requested_by"] == USER
    assert req["current_is_nettable"] is False and req["proposed_is_nettable"] is True
    imp = req["impact"]
    pos, fact = _expected_qi(data)
    # exact: every QI position of SAP_S4 × INTERNAL becomes nettable — equal to the fact's QI column
    assert imp["delta_nettable_qty"] == pytest.approx(float(sum((p["qty"] for p in pos), Decimal(0))))
    assert imp["delta_nettable_qty"] == pytest.approx(float(sum((f["quality_inspection_qty"] for f in fact), Decimal(0))))
    assert imp["delta_nettable_value_usd"] == pytest.approx(float(sum((p["value_usd"] for p in pos), Decimal(0))), abs=0.005)
    assert imp["affected_rows"] == len({(p["customer_key"], p["item_key"], p["inventory_category"]) for p in pos})
    assert imp["affected_customers"] == 1 and imp["affected_items"] == len({p["item_key"] for p in pos})
    assert imp["snapshot_date"] == fx.LATEST.isoformat()
    assert {c["category"] for c in imp["by_category"]} == {p["inventory_category"] for p in pos}
    assert set(imp["by_category"][0]) >= {"category", "delta_qty", "delta_value_usd"}
    assert imp["source"]["tier"] == "lakebase"
    prev = client.get(f"/api/rules/requests/{req['request_id']}/preview").json()
    assert prev["impact"]["delta_nettable_qty"] == imp["delta_nettable_qty"]
    assert set(prev["impact"]) >= {"snapshot_date", "delta_nettable_qty", "delta_nettable_value_usd", "affected_rows",
                                   "affected_customers", "affected_items", "by_category"}
    assert ("rule.request", USER, f"rule_change_request:{req['request_id']}") in audit_actions(stores)
    listing = client.get("/api/rules").json()
    assert [p["request_id"] for p in listing["pending"]] == [req["request_id"]] and listing["store"] == "lakebase"


def test_making_a_status_non_nettable_has_a_negative_delta(client, stores, data):
    key = {"source_system": "ORA_AMER", "holding_type": "CUSTOMER_CONSIGNMENT", "stock_status": "AVAILABLE"}
    req = create(client, key, nettable=False, reason="consigned stock at hospitals is not ours to net")
    pos = [p for p in data["inv_position_latest"] if p["source_system"] == "ORA_AMER"
           and p["holding_type"] == "CUSTOMER_CONSIGNMENT" and p["stock_status"] == "AVAILABLE"]
    assert req["impact"]["delta_nettable_qty"] == pytest.approx(-float(sum((p["qty"] for p in pos), Decimal(0))))
    assert req["impact"]["affected_customers"] == len({p["customer_key"] for p in pos}) == 3   # C1, C2, UNRESOLVED
    assert req["impact"]["direction"] == "becomes_non_nettable"


def test_duplicate_pending_and_no_change_answer_409(client, stores):
    assert propose(client).status_code == 201
    dup = propose(client, who="omar.planner@example.com")
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "duplicate_pending"
    same = propose(client, {**QI, "stock_status": "AVAILABLE"}, nettable=True)
    assert same.status_code == 409 and same.json()["error"]["code"] == "no_change"


def test_approve_bumps_the_version_in_one_transaction(client, stores):
    req = create(client)
    r = client.post(f"/api/rules/requests/{req['request_id']}/approve", json={"comment": "agreed with supply planning"},
                    headers=as_user(DEPLOYER))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["rule_version"] == 2
    assert out["request"]["status"] == "APPROVED" and out["request"]["resulting_rule_version"] == 2
    assert out["request"]["decided_by"] == DEPLOYER and out["request"]["decision_comment"] == "agreed with supply planning"
    row = stores.sql(f'SELECT is_nettable, rule_version, updated_by, rationale FROM "{APP_SCHEMA}".nettable_rule '
                     "WHERE source_system = 'SAP_S4' AND holding_type = 'INTERNAL' AND stock_status = 'QUALITY_INSPECTION'")
    assert row == [(True, 2, DEPLOYER, req["reason"])]
    unchanged = stores.sql(f'SELECT count(*) FROM "{APP_SCHEMA}".nettable_rule WHERE rule_version = 1')
    assert unchanged[0][0] == len(fx.SOURCES) * 2 * len(fx.STATUSES) - 1
    v = stores.sql(f'SELECT rule_version, approved_by, request_id FROM "{APP_SCHEMA}".rule_version ORDER BY 1')
    assert v == [(1, fx.SETUP_USER, None), (2, DEPLOYER, req["request_id"])]
    assert ("rule.approve", DEPLOYER, f"rule_change_request:{req['request_id']}") in audit_actions(stores)
    rules = client.get("/api/rules").json()
    assert rules["rule_version"] == 2 and rules["pending"] == []
    changed = next(x for x in rules["rules"] if x["source_system"] == "SAP_S4" and x["holding_type"] == "INTERNAL"
                   and x["stock_status"] == "QUALITY_INSPECTION")
    assert changed["is_nettable"] is True and changed["rule_version"] == 2 and changed["updated_by"] == DEPLOYER
    assert client.get("/api/meta").json()["rule_version"] == 2
    hist = client.get("/api/rules/history").json()["versions"]
    assert [h["rule_version"] for h in hist] == [2, 1] and hist[0]["request_id"] == req["request_id"]
    assert set(hist[0]) == {"rule_version", "approved_by", "approved_at", "summary", "request_id"}
    assert "SAP_S4 · INTERNAL · QUALITY_INSPECTION" in hist[0]["summary"]
    again = client.post(f"/api/rules/requests/{req['request_id']}/approve", json={}, headers=as_user(DEPLOYER))
    assert again.status_code == 409 and again.json()["error"]["code"] == "not_pending"


def test_version_drift_marks_the_request_stale_and_answers_409(client, stores):
    a = create(client)
    b = create(client, {**QI, "stock_status": "BLOCKED"}, reason="MRB stock is reworked within the week")
    assert client.post(f"/api/rules/requests/{a['request_id']}/approve", json={},
                       headers=as_user(DEPLOYER)).status_code == 200
    r = client.post(f"/api/rules/requests/{b['request_id']}/approve", json={}, headers=as_user(DEPLOYER))
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale"
    assert r.json()["error"]["request"]["status"] == "STALE"
    st = stores.sql(f'SELECT status, resulting_rule_version FROM "{APP_SCHEMA}".rule_change_request '
                    "WHERE request_id = %s", (b["request_id"],))
    assert st == [("STALE", None)], "the STALE status must be committed even though the call answers 409"
    blocked = stores.sql(f'SELECT is_nettable, rule_version FROM "{APP_SCHEMA}".nettable_rule '
                         "WHERE source_system = 'SAP_S4' AND holding_type = 'INTERNAL' AND stock_status = 'BLOCKED'")
    assert blocked == [(False, 1)]
    assert ("rule.stale", DEPLOYER, f"rule_change_request:{b['request_id']}") in audit_actions(stores)
    # re-proposing against the current version works
    again = propose(client, {**QI, "stock_status": "BLOCKED"}, reason="MRB stock is reworked within the week")
    assert again.status_code == 201 and again.json()["request"]["base_rule_version"] == 2


def test_concurrent_approvals_serialise_one_wins_one_goes_stale(client, stores):
    a = create(client)
    b = create(client, {**QI, "stock_status": "HOLD"}, reason="held stock is released same day here")
    results: dict[int, int] = {}

    def approve(rid: int) -> None:
        results[rid] = client.post(f"/api/rules/requests/{rid}/approve", json={}, headers=as_user(DEPLOYER)).status_code

    threads = [threading.Thread(target=approve, args=(x["request_id"],)) for x in (a, b)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results.values()) == [200, 409]
    assert stores.sql(f'SELECT max(rule_version) FROM "{APP_SCHEMA}".rule_version') == [(2,)]


def test_second_approver_rule(client, stores):
    stores.setenv(ERPINV_REQUIRE_SECOND_APPROVER="true")
    req = create(client, who=DEPLOYER)
    own = client.post(f"/api/rules/requests/{req['request_id']}/approve", json={}, headers=as_user(DEPLOYER))
    assert own.status_code == 403 and own.json()["error"]["code"] == "second_approver_required"
    other = client.post(f"/api/rules/requests/{req['request_id']}/approve", json={}, headers=as_user(BOOTSTRAP))
    assert other.status_code == 200 and other.json()["rule_version"] == 2
    stores.setenv(ERPINV_REQUIRE_SECOND_APPROVER="false")
    req2 = create(client, {**QI, "stock_status": "HOLD"}, who=DEPLOYER, reason="released the same day at 1000")
    assert client.post(f"/api/rules/requests/{req2['request_id']}/approve", json={},
                       headers=as_user(DEPLOYER)).status_code == 200


def test_reject_and_withdraw(client, stores):
    req = create(client)
    rid = req["request_id"]
    assert client.post(f"/api/rules/requests/{rid}/reject", json={"comment": "no"},
                       headers=as_user(USER)).status_code == 403                       # not an admin
    assert client.post(f"/api/rules/requests/{rid}/reject", json={},
                       headers=as_user(DEPLOYER)).status_code == 400                   # comment required
    r = client.post(f"/api/rules/requests/{rid}/reject", json={"comment": "QI release takes longer than stated"},
                    headers=as_user(DEPLOYER))
    assert r.status_code == 200 and r.json()["request"]["status"] == "REJECTED"
    assert client.post(f"/api/rules/requests/{rid}/reject", json={"comment": "again"},
                       headers=as_user(DEPLOYER)).status_code == 409
    assert ("rule.reject", DEPLOYER, f"rule_change_request:{rid}") in audit_actions(stores)
    # withdraw: requester only, PENDING only; afterwards the key can be proposed again
    w = create(client)
    assert client.post(f"/api/rules/requests/{w['request_id']}/withdraw",
                       headers=as_user(DEPLOYER)).status_code == 403                   # not the requester
    ok = client.post(f"/api/rules/requests/{w['request_id']}/withdraw", headers=as_user(USER))
    assert ok.status_code == 200 and ok.json()["request"]["status"] == "WITHDRAWN"
    assert client.post(f"/api/rules/requests/{w['request_id']}/withdraw", headers=as_user(USER)).status_code == 409
    assert propose(client).status_code == 201
    statuses = {r["status"] for r in client.get("/api/rules/requests").json()["rows"]}
    assert statuses == {"REJECTED", "WITHDRAWN", "PENDING"}
    only = client.get("/api/rules/requests", params={"status": "withdrawn"}).json()["rows"]
    assert [x["status"] for x in only] == ["WITHDRAWN"]
    assert set(only[0]) >= {"request_id", "source_system", "holding_type", "stock_status", "proposed_is_nettable",
                            "current_is_nettable", "base_rule_version", "reason", "status", "requested_by",
                            "requested_at", "decided_by", "decided_at", "decision_comment", "impact",
                            "resulting_rule_version"}


def test_unknown_and_invalid_request_ids(client, stores):
    assert client.post("/api/rules/requests/999/approve", json={}, headers=as_user(DEPLOYER)).status_code == 404
    assert client.get("/api/rules/requests/999/preview").status_code == 404
    assert client.post("/api/rules/requests/abc/approve", json={}, headers=as_user(DEPLOYER)).status_code == 400


def test_anonymous_cannot_propose(client, stores):
    r = client.post("/api/rules/requests", json={**QI, "proposed_is_nettable": True, "reason": "a long enough reason"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "sign_in_required"


def test_request_validation(client, stores):
    bad = [({**QI, "source_system": "ACME"}, "invalid_source_system"), ({**QI, "holding_type": "X"}, "invalid_holding_type"),
           ({**QI, "stock_status": "LOST"}, "invalid_stock_status")]
    for body, code in bad:
        r = client.post("/api/rules/requests", json={**body, "proposed_is_nettable": True, "reason": "long enough reason"},
                        headers=as_user(USER))
        assert r.status_code == 400 and r.json()["error"]["code"] == code
    r = client.post("/api/rules/requests", json={**QI, "proposed_is_nettable": "yes", "reason": "long enough reason"},
                    headers=as_user(USER))
    assert r.json()["error"]["code"] == "invalid_proposed_is_nettable"
    r = propose(client, reason="too short")
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_reason"
    r = client.post("/api/rules/requests", content=b"[1, 2]", headers={**as_user(USER), "Content-Type": "application/json"})
    assert r.status_code == 400

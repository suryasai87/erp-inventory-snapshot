"""Writes fail loudly in a fixed order: 400 validation → 503 store down / not provisioned / kiosk → 403 → 409."""
from __future__ import annotations

import pytest
from conftest import APP_SCHEMA, DEPLOYER, as_user, needs_pg

USER = "omar.planner@example.com"
GOOD_RULE = {"source_system": "SAP_S4", "holding_type": "INTERNAL", "stock_status": "QUALITY_INSPECTION",
             "proposed_is_nettable": True, "reason": "QI stock is released within two days"}


def calls(rid: int = 1):
    """(method, path, valid body, invalid body) of every governed write."""
    return [
        ("POST", "/api/rules/requests", GOOD_RULE, {**GOOD_RULE, "reason": "short"}),
        ("POST", f"/api/rules/requests/{rid}/approve", {"comment": "ok"}, {"comment": 42}),
        ("POST", f"/api/rules/requests/{rid}/reject", {"comment": "not now"}, {"comment": ""}),
        ("POST", "/api/admin/admins", {"email": "new.admin@example.com", "reason": "covers the EMEA region"},
         {"email": "not-an-email", "reason": "covers the EMEA region"}),
        ("DELETE", "/api/admin/admins/new.admin@example.com", {"reason": "left the planning team"}, {"reason": "x"}),
        ("POST", "/api/admin/refresh", {"reason": "re-snapshot with the new rules"}, {"reason": "re-snapshot", "snapshot_date": "12/09"}),
    ]


def send(client, method, path, body, who):
    return client.request(method, path, json=body, headers=as_user(who))


@pytest.mark.parametrize("i", range(6))
def test_400_comes_before_503_even_in_kiosk_mode_with_the_store_down(client, env, i):
    env.setenv(ERPINV_ALLOW_MUTATIONS="false")
    method, path, _good, bad = calls()[i]
    r = send(client, method, path, bad, USER)
    assert r.status_code == 400, (path, r.text)
    assert set(r.json()["error"]) >= {"code", "message"}


@pytest.mark.parametrize("i", range(6))
def test_503_kiosk_comes_before_403(client, env, i):
    env.setenv(ERPINV_ALLOW_MUTATIONS="false")
    method, path, good, _bad = calls()[i]
    r = send(client, method, path, good, USER)
    assert r.status_code == 503 and r.json()["error"]["code"] == "kiosk", (path, r.text)


@pytest.mark.parametrize("i", range(6))
def test_503_store_down_comes_before_403(client, env, i):
    method, path, good, _bad = calls()[i]
    r = send(client, method, path, good, USER)
    assert r.status_code == 503, (path, r.text)
    assert r.json()["error"]["code"] in ("store_unavailable", "circuit_open")


@needs_pg
@pytest.mark.parametrize("i", [1, 2, 3, 4, 5])
def test_403_comes_before_409(client, stores, i):
    """A non-admin hitting an admin write that would also conflict gets 403."""
    req = client.post("/api/rules/requests", json=GOOD_RULE, headers=as_user(USER)).json()["request"]
    client.post(f"/api/rules/requests/{req['request_id']}/reject", json={"comment": "closing it"},
                headers=as_user(DEPLOYER))                     # now not PENDING → an admin would get 409
    stores.fake.api_client.active = [{"run_id": 5, "state": {"life_cycle_state": "RUNNING"}}]
    method, path, good, _bad = calls(req["request_id"])[i]
    if i == 3:
        good = {"email": DEPLOYER, "reason": "already an admin anyway"}       # admin → 409 already_admin
    if i == 4:
        path = f"/api/admin/admins/{DEPLOYER}"                               # admin → 409 not_removable
    r = send(client, method, path, good, USER)
    assert r.status_code == 403, (path, r.text)
    r_admin = send(client, method, path, good, DEPLOYER)
    assert r_admin.status_code == 409, (path, r_admin.text)


@needs_pg
def test_missing_app_table_answers_503_run_the_setup_job(client, stores):
    stores.sql(f'CREATE SCHEMA IF NOT EXISTS "{APP_SCHEMA}_partial"')
    stores.sql(f'CREATE TABLE IF NOT EXISTS "{APP_SCHEMA}_partial".app_admin (email text primary key)')
    stores.setenv(ERPINV_APP_SCHEMA=f"{APP_SCHEMA}_partial")
    stores.lakebase(True)
    for method, path, good, _bad in calls():
        r = send(client, method, path, good, DEPLOYER)
        assert r.status_code == 503, (path, r.text)
        err = r.json()["error"]
        assert err["code"] == "not_provisioned" and "run the setup job" in err["message"], err
        assert "rule_change_request" in err["message"]
    h = client.get("/api/health").json()["app_store"]
    assert h["ok"] is False and "nettable_rule" in h["missing"]
    # reads fall back instead of failing
    rules = client.get("/api/rules").json()
    assert rules["store"] == "unavailable" and rules["rule_version"] == 1


@needs_pg
def test_missing_grants_answer_503_not_provisioned(client, stores, monkeypatch, pg_loaded):
    """The app role without DML on the app schema (42501) is a provisioning gap → 503, never a fake 403 or a 500."""
    from psycopg_pool import ConnectionPool

    stores.sql("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'erpinv_app_sp') THEN "
               "CREATE ROLE erpinv_app_sp NOLOGIN; END IF; END $$")
    stores.sql(f'GRANT USAGE ON SCHEMA "{APP_SCHEMA}" TO erpinv_app_sp')
    stores.sql(f'GRANT SELECT ON ALL TABLES IN SCHEMA "{APP_SCHEMA}" TO erpinv_app_sp')
    limited = ConnectionPool(pg_loaded + " options='-c role=erpinv_app_sp'", kwargs={"autocommit": True}, min_size=0,
                             max_size=2, open=True)
    try:
        stores.pool = limited
        stores.lakebase(True)
        r = send(client, "POST", "/api/rules/requests", GOOD_RULE, USER)
        assert r.status_code == 503 and r.json()["error"]["code"] == "not_provisioned", r.text
        assert "missing privileges" in r.json()["error"]["message"]
    finally:
        limited.close()

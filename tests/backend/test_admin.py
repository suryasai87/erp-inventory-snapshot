"""In-app admin delegation (real PostgreSQL), the SCIM workspace-user picker, the audit trail and the daily-job
refresh / run list."""
from __future__ import annotations

import pytest
from conftest import APP_SCHEMA, BOOTSTRAP, DEPLOYER, as_user, needs_pg

NEW = "ana.lead@example.com"
OUTSIDER = "partner.user@customer-example.org"


def grant(client, email, who=DEPLOYER, reason="covers supply planning for EMEA"):
    return client.post("/api/admin/admins", json={"email": email, "reason": reason}, headers=as_user(who))


def revoke(client, email, who=DEPLOYER, reason="moved to another team"):
    return client.request("DELETE", f"/api/admin/admins/{email}", json={"reason": reason}, headers=as_user(who))


@needs_pg
def test_grant_is_effective_on_the_next_request_without_redeploy(client, stores):
    assert client.get("/api/me", headers=as_user(NEW)).json()["is_admin"] is False
    r = grant(client, NEW)
    assert r.status_code == 201, r.text
    assert r.json()["email"] == NEW and r.json()["granted_by"] == DEPLOYER and "warning" not in r.json()
    me = client.get("/api/me", headers=as_user(NEW)).json()
    assert me["is_admin"] is True and me["admin_source"] == "granted"
    assert grant(client, "omar.planner@example.com", who=NEW).status_code == 201      # the new admin can grant
    listing = client.get("/api/admin/admins", headers=as_user(NEW)).json()
    got = {(a["email"], a["source"], a["removable"]) for a in listing["admins"]}
    assert (DEPLOYER, "deployer", False) in got and (BOOTSTRAP, "bootstrap", False) in got
    assert (NEW, "granted", True) in got and ("omar.planner@example.com", "granted", True) in got
    row = next(a for a in listing["admins"] if a["email"] == NEW)
    assert set(row) >= {"email", "source", "granted_by", "granted_at", "reason", "removable"}
    assert row["reason"] == "covers supply planning for EMEA"
    actions = stores.sql(f'SELECT action, actor, target, detail->>\'reason\' FROM "{APP_SCHEMA}".audit_event ORDER BY event_id')
    assert ("admin.grant", DEPLOYER, f"app_admin:{NEW}", "covers supply planning for EMEA") in actions


@needs_pg
def test_any_email_domain_is_allowed_with_a_warning(client, stores):
    r = grant(client, OUTSIDER)
    assert r.status_code == 201 and "not a workspace user yet" in r.json()["warning"]


@needs_pg
def test_revoke_then_regrant(client, stores):
    grant(client, NEW)
    r = revoke(client, NEW)
    assert r.status_code == 200 and r.json()["revoked_by"] == DEPLOYER
    assert client.get("/api/me", headers=as_user(NEW)).json()["is_admin"] is False
    assert revoke(client, NEW).status_code == 404
    assert grant(client, NEW, reason="back on the planning team").status_code == 201
    assert client.get("/api/me", headers=as_user(NEW)).json()["is_admin"] is True
    rows = stores.sql(f'SELECT action FROM "{APP_SCHEMA}".audit_event WHERE target = %s ORDER BY event_id', (f"app_admin:{NEW}",))
    assert [r[0] for r in rows] == ["admin.grant", "admin.revoke", "admin.grant"]
    # the UI sends the email URL-encoded (%40) with a JSON body
    grant(client, "omar.planner@example.com")
    enc = client.request("DELETE", "/api/admin/admins/omar.planner%40example.com", json={"reason": "cover period ended"},
                         headers=as_user(DEPLOYER))
    assert enc.status_code == 200 and enc.json()["email"] == "omar.planner@example.com"
    # reason via query parameter (some clients drop DELETE bodies)
    q = client.delete(f"/api/admin/admins/{NEW}", params={"reason": "temporary cover ended"}, headers=as_user(DEPLOYER))
    assert q.status_code == 200


@needs_pg
def test_deployer_bootstrap_and_duplicates_answer_409(client, stores):
    r = revoke(client, DEPLOYER)
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_removable" and "deployer" in r.json()["error"]["message"]
    r = revoke(client, BOOTSTRAP)
    assert r.status_code == 409 and "bootstrap" in r.json()["error"]["message"]
    assert grant(client, BOOTSTRAP).status_code == 409
    grant(client, NEW)
    assert grant(client, NEW).json()["error"]["code"] == "already_admin"


@needs_pg
def test_last_admin_cannot_be_removed(client, stores):
    stores.setenv(ERPINV_PLATFORM_ADMINS="")
    stores.sql(f'INSERT INTO "{APP_SCHEMA}".app_admin (email, granted_by, reason) VALUES (%s, %s, %s)',
               (NEW, "setup@example.com", "seeded for the test"))
    r = revoke(client, NEW, who=NEW)
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_admin"
    assert client.get("/api/admin/admins", headers=as_user(NEW)).json()["admins"][0]["removable"] is False
    assert grant(client, "omar.planner@example.com", who=NEW).status_code == 201
    assert revoke(client, NEW, who=NEW).status_code == 200
    assert client.get("/api/me", headers=as_user("omar.planner@example.com")).json()["is_admin"] is True


@needs_pg
def test_non_admins_get_403(client, stores):
    for method, path, body in [("GET", "/api/admin/admins", None), ("GET", "/api/admin/audit", None),
                               ("GET", "/api/admin/runs", None), ("GET", "/api/admin/workspace-users?q=ana", None),
                               ("POST", "/api/admin/admins", {"email": NEW, "reason": "trying to self-grant"}),
                               ("DELETE", f"/api/admin/admins/{BOOTSTRAP}", {"reason": "trying to remove someone"}),
                               ("POST", "/api/admin/refresh", {"reason": "trying to refresh the data"})]:
        r = client.request(method, path, json=body, headers=as_user("someone@example.com"))
        assert r.status_code == 403, (path, r.text)
        assert r.json()["error"]["code"] == "admin_required"


@needs_pg
def test_audit_list_newest_first(client, stores):
    grant(client, NEW)
    revoke(client, NEW)
    a = client.get("/api/admin/audit", params={"limit": 1}, headers=as_user(DEPLOYER)).json()
    assert a["source"]["tier"] == "lakebase" and len(a["rows"]) == 1
    assert a["rows"][0]["action"] == "admin.revoke"
    assert set(a["rows"][0]) == {"event_id", "event_ts", "actor", "action", "target", "detail"}
    assert client.get("/api/admin/audit", params={"limit": "x"}, headers=as_user(DEPLOYER)).status_code == 400


def test_store_down_bootstrap_admins_still_work_and_changes_answer_503(client):
    assert client.get("/api/me", headers=as_user(DEPLOYER)).json()["admin_source"] == "deployer"
    listing = client.get("/api/admin/admins", headers=as_user(BOOTSTRAP))
    assert listing.status_code == 200 and {a["email"] for a in listing.json()["admins"]} == {DEPLOYER, BOOTSTRAP}
    assert grant(client, NEW).status_code == 503
    assert client.get("/api/admin/audit", headers=as_user(DEPLOYER)).json()["rows"] == []


# ---------------------------------------------------------------------------------------------- SCIM picker

def test_workspace_user_search_sanitises_the_query(client, env):
    r = client.get("/api/admin/workspace-users", params={"q": 'an"a\\ or userName pr "x'}, headers=as_user(DEPLOYER))
    assert r.status_code == 200
    f = env.fake.users.filters[-1]
    assert f.count('"') == 4 and "\\" not in f                       # only the two quoted terms, nothing injected
    hits = client.get("/api/admin/workspace-users", params={"q": "ana"}, headers=as_user(DEPLOYER)).json()
    assert hits["source"] == "scim" and hits["users"] == [{"userName": NEW, "displayName": "Ana Lead"}]
    short = client.get("/api/admin/workspace-users", params={"q": "a"}, headers=as_user(DEPLOYER)).json()
    assert short["users"] == [] and short["source"] == "none" and "at least" in short["reason"]
    long_q = client.get("/api/admin/workspace-users", params={"q": "x" * 500}, headers=as_user(DEPLOYER))
    assert long_q.status_code == 200 and len(env.fake.users.filters[-1]) < 200


def test_workspace_user_search_degrades_when_scim_fails(client, env):
    def boom(**_):
        raise PermissionError("SCIM not readable by the app SP")

    env.fake.users.list = boom
    r = client.get("/api/admin/workspace-users", params={"q": "omar"}, headers=as_user(DEPLOYER))
    assert r.status_code == 200 and r.json()["source"] == "none" and "type the full email" in r.json()["reason"]


# ---------------------------------------------------------------------------------------------- jobs

@needs_pg
def test_refresh_triggers_the_daily_job_with_skip_landing_and_an_idempotency_token(client, stores):
    r = client.post("/api/admin/refresh", json={"reason": "re-snapshot after the QI rule change"}, headers=as_user(DEPLOYER))
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["run_url"] == f"https://example.cloud.databricks.com/jobs/222/runs/{out['run_id']}"
    assert out["snapshot_date"] == "2026-12-09"                       # default: the latest snapshot date
    calls = [c for c in stores.fake.api_client.calls if c[1] == "/api/2.2/jobs/run-now"]
    body = calls[-1][2]
    assert body["job_id"] == 222 and body["job_parameters"] == {"snapshot_date": "2026-12-09", "skip_landing": "true"}
    assert body["idempotency_token"]
    again = client.post("/api/admin/refresh", json={"reason": "re-snapshot after the QI rule change"},
                        headers=as_user(DEPLOYER)).json()
    assert again["run_id"] == out["run_id"], "a double click must not start a second run"
    dated = client.post("/api/admin/refresh", json={"reason": "rebuild one past date", "snapshot_date": "2026-12-08"},
                        headers=as_user(DEPLOYER)).json()
    assert dated["snapshot_date"] == "2026-12-08" and dated["run_id"] != out["run_id"]
    actions = stores.sql(f"SELECT action, detail->>'snapshot_date' FROM \"{APP_SCHEMA}\".audit_event ORDER BY event_id")
    assert ("snapshot.refresh", "2026-12-09") in actions and ("snapshot.refresh", "2026-12-08") in actions


@needs_pg
def test_refresh_conflicts_and_configuration(client, stores):
    stores.fake.api_client.active = [{"run_id": 5, "run_page_url": "https://example.cloud.databricks.com/jobs/222/runs/5"}]
    r = client.post("/api/admin/refresh", json={"reason": "re-snapshot please, thanks"}, headers=as_user(DEPLOYER))
    assert r.status_code == 409 and r.json()["error"]["code"] == "run_in_progress" and r.json()["error"]["run_id"] == 5
    stores.fake.api_client.active = []
    future = client.post("/api/admin/refresh", json={"reason": "re-snapshot please, thanks", "snapshot_date": "2099-01-01"},
                         headers=as_user(DEPLOYER))
    assert future.status_code == 400
    stores.setenv(ERPINV_DAILY_JOB_ID=None)
    nc = client.post("/api/admin/refresh", json={"reason": "re-snapshot please, thanks"}, headers=as_user(DEPLOYER))
    assert nc.status_code == 503 and nc.json()["error"]["code"] == "job_not_configured"


def test_runs_list_and_jobs_api_down(client, env):
    r = client.get("/api/admin/runs", headers=as_user(DEPLOYER)).json()
    assert len(r["runs"]) == 1
    run = r["runs"][0]
    assert set(run) >= {"run_id", "state", "result", "start_time", "end_time", "run_url", "snapshot_date"}
    assert run["state"] == "TERMINATED" and run["result"] == "SUCCESS" and run["snapshot_date"] == "2026-12-09"
    assert run["start_time"].endswith("Z")
    env.fake.api_client.fail_jobs = True
    down = client.get("/api/admin/runs", headers=as_user(DEPLOYER))
    assert down.status_code == 200 and down.json()["runs"] == [] and "unavailable" in down.json()["reason"]


@pytest.mark.parametrize("value", ["", "  ", "too short"])
def test_refresh_requires_a_reason(client, value):
    r = client.post("/api/admin/refresh", json={"reason": value}, headers=as_user(DEPLOYER))
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_reason"

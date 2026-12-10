"""Pure logic of the setup scripts: serve tables / primary keys, Lakebase role + grants, sync freshness, rules_sync
version planning and effective_from semantics, metric view YAML."""
from __future__ import annotations

import datetime as dt

import yaml

from src.pipeline import ddl
from src.setup import lakebase_setup as ls
from src.setup import metric_view as mv
from src.setup import rules_sync as rs


def test_serve_tables_all_have_primary_keys(root):
    model = ddl.warehouse_model(root)
    served = ls.serve_tables(model)
    names = [t for t, _pk, _p in served]
    assert names == [t for t, s in model["tables"].items() if s.get("serve")]
    assert len(names) == 13
    for t, pk, policy in served:
        cols = {c["name"] for c in ddl.table_columns(model, t)}
        assert pk and set(pk) <= cols
        assert policy == ("TRIGGERED" if t in ddl.TRIGGERED_SYNC else "SNAPSHOT")
        assert model["tables"][t]["layer"] == "gold"
    assert dict((t, pk) for t, pk, _ in served)["inv_position_latest"] == ["position_id"]


def test_role_id_and_grants():
    cid = "11111111-2222-4333-8444-555555555555"
    assert ls.role_id_for(cid) == f"dbrx-apps-{cid}"
    g = ls.pg_grants("erp_inv_serving", "erpinv_app", cid)
    assert f'GRANT USAGE ON SCHEMA "erp_inv_serving" TO "{cid}"' in g
    assert any("ALTER DEFAULT PRIVILEGES IN SCHEMA \"erp_inv_serving\" GRANT SELECT ON TABLES" in s for s in g)
    assert any("SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA \"erpinv_app\"" in s for s in g)
    assert any("USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA \"erpinv_app\"" in s for s in g)
    assert any("ALTER DEFAULT PRIVILEGES IN SCHEMA \"erpinv_app\" GRANT USAGE, SELECT, UPDATE ON SEQUENCES" in s for s in g)
    u = ls.uc_grants("main", "erp_inv_gold", "erp_inv_serving", cid)
    assert u[0] == f"GRANT USE CATALOG ON CATALOG `main` TO `{cid}`"
    assert all("USE SCHEMA, SELECT" in s for s in u[1:])


def test_app_sql_renders(root):
    sql = ls.render_app_sql(root, "erpinv_app")
    assert "{schema}" not in sql and "CREATE TABLE IF NOT EXISTS erpinv_app.nettable_rule" in sql


def test_assess_freshness():
    online = "SYNCED_TABLE_ONLINE_NO_PENDING_UPDATE"

    def st(ver, state=online):
        return {"detailed_state": state, "last_sync": {"sync_end_time": "2026-12-09T07:22:01.280134Z",
                                                       "delta_table_sync_info": {"delta_commit_version": ver}}}

    # an incremental update over an unchanged table completes without advancing sync_end: still fresh
    assert ls.assess(st(4), 4, "COMPLETED")[0] == "fresh"
    assert ls.assess(st(4), 5, "COMPLETED")[0] == "waiting"
    assert ls.assess(st(5), 5, "RUNNING")[0] == "waiting"
    assert ls.assess(st(5), 5, None)[0] == "fresh"                      # just created, initial sync done
    assert ls.assess({"detailed_state": "SYNCED_TABLE_PROVISIONING"}, 3)[0] == "waiting"
    assert ls.assess(st(5, "SYNCED_TABLE_OFFLINE_FAILED"), 5)[0] == "failed"
    assert ls.assess(st(5), 5, "FAILED")[0] == "failed"


def test_effective_from_semantics():
    d = dt.date
    assert rs.effective_from(d(2026, 12, 10), d(2026, 9, 11), d(2026, 12, 9)) == d(2026, 12, 10)   # normal daily
    assert rs.effective_from(d(2026, 12, 10), d(2026, 9, 11), d(2026, 12, 10)) == d(2026, 12, 10)  # rebuild latest
    assert rs.effective_from(d(2026, 12, 5), d(2026, 9, 11), d(2026, 12, 10)) == d(2026, 12, 10)   # back-fill
    assert rs.effective_from(d(2026, 12, 10), d(2026, 12, 12), d(2026, 12, 12)) == d(2026, 12, 12)


def test_plan_versions_rebuilds_intermediates():
    k1, k2 = ("SAP_S4", "INTERNAL", "QUALITY_INSPECTION"), ("SAP_S4", "INTERNAL", "AVAILABLE")
    v1 = {k1: {"is_nettable": False, "rationale": "a"}, k2: {"is_nettable": True, "rationale": "b"}}
    lb_current = {k1: {"is_nettable": True, "rationale": "qi ok"}, k2: {"is_nettable": False, "rationale": "c"}}
    versions = {1: {}, 2: {}, 3: {}}
    reqs = {2: {"source_system": "SAP_S4", "holding_type": "INTERNAL", "stock_status": "QUALITY_INSPECTION",
                "proposed_is_nettable": True, "reason": "qi ok"}}
    plan = rs.plan_versions(versions, lb_current, reqs, {1: v1})
    assert [v for v, _r in plan] == [2, 3]
    assert plan[0][1][k1]["is_nettable"] is True and plan[0][1][k2]["is_nettable"] is True
    assert plan[1][1] == lb_current
    assert rs.plan_versions({1: {}}, v1, {}, {1: v1}) == []
    assert rs.same_rules(v1, v1) == [] and rs.same_rules(v1, lb_current)


def test_metric_view_yaml():
    doc = yaml.safe_load(mv.render_yaml("cat", "gold"))
    assert doc["version"] == 1.1 and doc["source"] == "cat.gold.fact_inventory_snapshot_daily"
    measures = {m["name"]: m for m in doc["measures"]}
    assert list(measures) == ["On Hand Qty", "Nettable Qty", "Non-Nettable Qty", "On Hand Value USD",
                              "Nettable Value USD", "Non-Nettable Value USD", "Expiring 30d Qty", "Nettable %"]
    for name, m in measures.items():
        if name != "Nettable %":
            assert m["window"] == [{"order": "Snapshot Date", "range": "current", "semiadditive": "last"}]
        assert 3 <= len(m["synonyms"]) <= 10
    dims = [d["name"] for d in doc["dimensions"]]
    for want in ("Snapshot Date", "ERP", "Category", "Holding Type", "Customer", "Global Customer", "Item", "Franchise"):
        assert want in dims
    assert {j["name"] for j in doc["joins"]} == {"dim_item", "dim_customer", "dim_erp_source"}
    assert "semi-additive" in doc["comment"]

"""Reference data covers every code the encoders emit, and the generator's constants agree with model/warehouse.yml."""
from __future__ import annotations

from src.pipeline import ddl
from src.synth import constants as C
from src.synth import reference as R
from src.synth.sim import Simulation


def test_constants_match_warehouse_model(root):
    m = ddl.warehouse_model(root)
    assert [s["code"] for s in m["stock_statuses"]] == C.STOCK_STATUSES
    assert [s["column"] for s in m["stock_statuses"]] == [f"{s.lower()}_qty" for s in C.STOCK_STATUSES]
    assert m["holding_types"] == C.HOLDING_TYPES
    assert m["inventory_categories"] == C.CATEGORIES
    st = R.dim_stock_status()
    assert list(st["precedence"]) == [s["precedence"] for s in m["stock_statuses"]]
    assert list(st["label"]) == [s["label"] for s in m["stock_statuses"]]


def test_reference_tables_match_contract_columns(root):
    m = ddl.warehouse_model(root)
    for name, df in R.static_tables(Simulation().m).items():
        assert list(df.columns) == [c for c, _t in ddl.expected_columns_warehouse(m, name)], name
        pk = m["tables"][name]["primary_key"]
        assert not df.duplicated(pk).any(), name
        assert df[pk].notna().all().all(), name


def test_category_map_covers_every_item_attribute(short_window):
    cm = R.ref_item_category_map()
    have = {(r.source_system, r.source_attribute, r.source_value) for r in cm.itertuples()}
    jde = short_window["jde_f4101"]
    assert {("" + s, "IMGLPT", v) for s, v in zip(jde["_source_system"], jde["IMGLPT"])} <= have
    ora = short_window["ora_mtl_system_items_b"]
    assert {(s, "item_type", v) for s, v in zip(ora["_source_system"], ora["item_type"])} <= have
    sap = short_window["sap_mara"]
    assert {(s, "MTART", v) for s, v in zip(sap["_source_system"], sap["MTART"])} <= have
    assert ("SAP_S4", "MTART", "ZIMP") in have


def test_status_map_covers_every_code(short_window, quarantine_window):
    sm = R.ref_source_status_map()
    have = {(r.source_system, r.code_type, r.source_code) for r in sm.itertuples()}
    for w in (short_window, quarantine_window):
        lots = w["jde_f4108"]
        assert {(s, "JDE_LOT_STATUS", v) for s, v in zip(lots["_source_system"], lots["IOLOTS"])} <= have
        li = w["jde_f41021"]
        assert {(s, "JDE_LOT_STATUS", v) for s, v in zip(li["_source_system"], li["LILOTS"])} <= have
        ms = w["ora_mtl_material_statuses_b"]
        assert {(s, "ORA_MATERIAL_STATUS", v) for s, v in zip(ms["_source_system"], ms["status_code"])} <= have
    for col in ("LABST", "INSME", "SPEME", "UMLME", "EINME", "RETME", "CLABS", "CINSM", "CSPEM", "CUMLM", "CEINM",
                "CRETM", "KULAB", "KUINS", "KUEIN"):
        assert ("SAP_S4", "SAP_STOCK_COLUMN", col) in have


def test_default_rules_v1():
    r = R.ref_nettable_rule_v1()
    assert len(r) == len(C.SOURCES) * 2 * len(C.STOCK_STATUSES)
    assert set(r[r["is_nettable"]]["stock_status"]) == {"AVAILABLE"}
    assert (r["rule_version"] == 1).all() and (r["effective_from"] == C.SIM_START).all()


def test_customer_xref_cross_erp_share():
    x = R.ref_customer_xref(Simulation().m)
    per = x.groupby("global_customer_id")["source_system"].nunique()
    assert 280 <= len(per) <= 340
    assert 0.10 <= (per >= 2).mean() <= 0.20
    assert sorted(x[x["global_customer_id"] == "GC-00001"]["source_system"]) == sorted(C.S8_SOURCES)

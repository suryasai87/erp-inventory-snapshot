"""Oracle invariants and the twelve planted stories, checked directly on the truth / oracle (no bronze)."""
from __future__ import annotations

import datetime as dt

import numpy as np

from src.synth import constants as C
from src.synth.oracle import STATUS_COLUMN, RuleSet, fact_for_day
from src.synth.sim import Simulation


def test_status_columns_sum_to_on_hand(oracle_days):
    for day, (fact, _i) in oracle_days.items():
        s = sum(fact[STATUS_COLUMN[x]] for x in C.STOCK_STATUSES)
        assert (s == fact["on_hand_qty"]).all(), day
        assert (fact["non_nettable_qty"] == fact["on_hand_qty"] - fact["nettable_qty"]).all()
        assert (fact["non_nettable_value_usd"] == fact["on_hand_value_usd"] - fact["nettable_value_usd"]).all()


def test_nettable_le_on_hand_without_negatives(oracle_days):
    key = ["source_system", "customer_key", "item_key", "inventory_category"]
    for day, (fact, info) in oracle_days.items():
        p = info["position_frame"]
        neg = p[p["qty"] < 0][key].drop_duplicates()
        assert set(neg["source_system"]) <= {"JDE_AMER"}, day
        m = fact.merge(neg.assign(_neg=True), on=key, how="left")
        clean = m[m["_neg"].isna()]
        assert len(clean) > 0.99 * len(fact)
        assert (clean["nettable_qty"] >= 0).all() and (clean["nettable_qty"] <= clean["on_hand_qty"]).all(), day
        assert (clean["expiring_30d_qty"] <= clean["nettable_qty"]).all(), day


def test_grain_unique_and_categories(oracle_days):
    for _day, (fact, _i) in oracle_days.items():
        assert not fact.duplicated(["source_system", "customer_key", "item_key", "inventory_category"]).any()
        assert set(fact["inventory_category"]) == set(C.CATEGORIES)
        for src in C.SOURCES:
            assert set(fact[fact["source_system"] == src]["inventory_category"]) == set(C.CATEGORIES)
        wip = fact[fact["wip_in_process_qty"] != 0]
        assert (wip["inventory_category"] == "WIP").all() and (wip["holding_type"] == "INTERNAL").all()


def test_rule_set_changes_nettable_only(oracle_days):
    fact, info = oracle_days[C.HISTORY_END]
    pos = info["position_frame"]
    rules = RuleSet.default()
    v2 = dict(rules.rules[1])
    v2[("SAP_S4", "INTERNAL", "QUALITY_INSPECTION")] = True
    later = RuleSet({1: rules.rules[1], 2: v2}, {1: C.SIM_START, 2: C.HISTORY_END})
    f2 = fact_for_day(pos, C.HISTORY_END, later, info["effective"])
    assert (f2["rule_version"] == 2).all()
    sap_i = (f2["source_system"] == "SAP_S4") & (f2["holding_type"] == "INTERNAL")
    assert (f2["on_hand_qty"] == fact["on_hand_qty"]).all()
    delta = (f2.loc[sap_i, "nettable_qty"] - fact.loc[sap_i, "nettable_qty"]).sum()
    assert delta == fact.loc[sap_i, "quality_inspection_qty"].sum() > 0
    assert (f2.loc[~sap_i, "nettable_qty"] == fact.loc[~sap_i, "nettable_qty"]).all()


# ------------------------------------------------------------------------------------------- stories in truth
def test_s1_missing_extract_carried_forward(oracle_days):
    f20, _ = oracle_days[dt.date(2026, 11, 20)]
    f21, i21 = oracle_days[C.S1_MISSING[1]]
    assert i21["effective"]["JDE_AMER"] == dt.date(2026, 11, 20)
    w20, w21 = f20[f20["source_system"] == "JDE_AMER"], f21[f21["source_system"] == "JDE_AMER"]
    assert w21["is_carried_forward"].all() and not f21[f21["source_system"] != "JDE_AMER"]["is_carried_forward"].any()
    a = w20.set_index(["customer_key", "item_key", "inventory_category"])["on_hand_qty"]
    b = w21.set_index(["customer_key", "item_key", "inventory_category"])["on_hand_qty"]
    assert a.sort_index().equals(b.sort_index())


def _blocked(fact, src, cat):
    return fact[(fact["source_system"] == src) & (fact["inventory_category"] == cat)]["blocked_qty"].sum()


def test_s2_quarantine(oracle_days):
    before = _blocked(oracle_days[dt.date(2026, 11, 24)][0], "ORA_INTL", "FG")
    during = [_blocked(oracle_days[d][0], "ORA_INTL", "FG") for d in (dt.date(2026, 11, 25), dt.date(2026, 11, 30),
                                                                      dt.date(2026, 12, 3))]
    after = _blocked(oracle_days[C.S2_RELEASE][0], "ORA_INTL", "FG")
    assert all(x > 2 * before for x in during) and after < 0.5 * during[-1]


def test_s3_expiry_wave(oracle_days):
    def cons(day, col):
        f = oracle_days[day][0]
        return f[(f["source_system"] == "ORA_AMER") & (f["holding_type"] == "CUSTOMER_CONSIGNMENT")][col].sum()

    assert cons(dt.date(2026, 11, 1), "expiring_30d_qty") > 3 * max(1, cons(dt.date(2026, 9, 11), "expiring_30d_qty"))
    assert cons(dt.date(2026, 11, 29), "expired_qty") == 0
    assert cons(dt.date(2026, 11, 30), "expired_qty") > 0
    assert cons(dt.date(2026, 12, 7), "expired_qty") == 0


def test_s6_negative_on_hand(oracle_days):
    for _day, (_f, info) in oracle_days.items():
        assert C.S6_NEG_RANGE[0] <= info["negative"]["JDE_AMER"] <= C.S6_NEG_RANGE[1]
        assert all(info["negative"][s] == 0 for s in C.SOURCES if s != "JDE_AMER")


def test_s7_unresolved_customer(oracle_days):
    fact, info = oracle_days[C.HISTORY_END]
    assert info["unresolved"]["ORA_AMER"][0] > 0
    assert (fact["customer_key"] == "ORA_AMER|UNRESOLVED").any()
    assert all(info["unresolved"][s][0] == 0 for s in C.SOURCES if s != "ORA_AMER")


def test_s8_cross_erp_customer(oracle_days):
    fact, _ = oracle_days[C.HISTORY_END]
    keys = fact[fact["global_customer_id"] == "GC-00001"]["customer_key"].unique()
    assert sorted(k.split("|")[0] for k in keys) == sorted(C.S8_SOURCES)


def test_s9_zimp_items_are_fg():
    si = Simulation().m.src_items
    z = si[(si["source"] == "SAP_S4") & (si["sap_mtart"] == "ZIMP")]
    assert len(z) and (z["category"] == "FG").all()


def test_s10_s11_s12(oracle_days):
    for day, (fact, info) in oracle_days.items():
        sap_i = fact[(fact["source_system"] == "SAP_S4") & (fact["holding_type"] == "INTERNAL")]
        assert sap_i["non_nettable_location_qty"].sum() > 0, day
        assert info["vendor_qty"]["ORA_AMER"] > 0
        apac_rm = fact[(fact["source_system"] == "JDE_APAC") & (fact["inventory_category"] == "RM")]
        assert apac_rm["quality_inspection_qty"].sum() > 0, day


def test_values_are_exact_cents(oracle_days):
    _f, info = oracle_days[C.HISTORY_END]
    pos = info["position_frame"]
    q, c = pos["qty"].to_numpy().astype(object), pos["cost_micro"].to_numpy().astype(object)
    fx = np.array([info["fx_e8"][x] for x in pos["currency"]], dtype=object)
    exact = q * c * fx
    assert all(abs(int(e) - int(v) * 10 ** 15) <= 10 ** 15 // 2 for e, v in zip(exact[:2000], pos["value_cents"][:2000]))

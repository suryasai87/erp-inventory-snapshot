"""Every encoding trap T1–T10 of contracts/synthetic_spec.md is present in the bronze output, and each one encodes the
truth exactly (decoding it by hand gives the truth back)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import numpy as np

from src.synth import constants as C
from src.synth.sim import Simulation

DAY = dt.date(2026, 9, 11)


def _day(t, day=DAY):
    return t[t["_extract_date"] == day]


def _truth(day=DAY):
    for st in Simulation().run(day):
        last = st
    return last


def test_t1_jde_mcu_right_justified(short_window):
    for t, col in (("jde_f41021", "LIMCU"), ("jde_f4108", "IOMCU"), ("jde_f0006", "MCMCU"), ("jde_f4801", "WAMCU")):
        v = short_window[t][col]
        assert (v.str.len() == 12).all(), t
        assert v.str.startswith(" ").all(), t
        assert (v.str.strip().str.len() < 12).all()


def test_t2_jdeemea_two_implied_decimals(short_window):
    truth = _truth()
    li = _day(short_window["jde_f41021"])
    w91 = li[li["_source_system"] == "JDE_EMEA"]
    t91 = truth.slices[truth.slices["source"] == "JDE_EMEA"]
    assert int(w91["LIPQOH"].sum()) * 10 == int(t91["qty"].sum())        # ×100 stored vs milli-units
    apac = li[li["_source_system"] == "JDE_APAC"]
    assert int(apac["LIPQOH"].sum()) * 1000 == int(truth.slices[truth.slices["source"] == "JDE_APAC"]["qty"].sum())
    wo = _day(short_window["jde_f4801"])
    o91 = truth.orders[truth.orders["source"] == "JDE_EMEA"]
    assert int(wo[wo["_source_system"] == "JDE_EMEA"]["WAUORG"].sum()) * 10 == int(o91["qty"].sum())


def test_t3_jde_cost_implied_decimals_and_level1_for_consignment(short_window):
    co = _day(short_window["jde_f4105"])
    lvl1 = co[co["COMCU"].str.strip() == ""]
    assert (lvl1["COMCU"] == " " * 12).all() and len(lvl1) > 0
    bu = _day(short_window["jde_f0006"])
    csg = set(bu[bu["MCRP01"] == "CSG"]["MCMCU"].str.strip())
    assert csg and not (set(co["COMCU"].str.strip()) & csg)           # consignment branches: level 1 only
    sim = Simulation()
    l1 = sim.m.jde_level1
    src = "JDE_APAC"
    items = sim.m.src_items[sim.m.src_items["source"] == src]
    native = dict(zip(items["item_pos"], items["native_id"]))
    want = {(native[r.item_pos]): int(r.cost_micro) for r in l1[l1["source"] == src].itertuples()}
    got = lvl1[(lvl1["_source_system"] == src) & (lvl1["COLEDG"] == "07")]
    assert {int(r.COITM): int(r.COUNCS) * 100 for r in got.itertuples()} == want      # COUNCS ×10⁴ → micro-units
    assert set(co["COLEDG"]) == {"07", "02"}


def test_t4_jde_julian_expiry(short_window):
    lots = _day(short_window["jde_f4108"])
    assert (lots["IOMMEJ"] == 0).any() and (lots["IOMMEJ"] > 0).any()
    truth = _truth()
    s = truth.slices
    s = s[(s["source"].isin(["JDE_APAC", "JDE_AMER", "JDE_EMEA"])) & (s["lot"] != "")]
    exp = {(r.lot): r.expiry for r in s.itertuples()}
    for r in lots[lots["IOMMEJ"] > 0].head(300).itertuples():
        j = int(r.IOMMEJ)
        d = dt.date(1900 + j // 1000, 1, 1) + dt.timedelta(days=j % 1000 - 1)
        assert C.day_num(d) == exp[r.IOLOTN]


def test_t5_sap_batch_stock_in_mard_and_mchb(short_window):
    marc = _day(short_window["sap_marc"])
    batch = set(marc[marc["XCHPF"] == "X"]["MATNR"])
    share = len(batch) / marc["MATNR"].nunique()
    assert 0.5 <= share <= 0.7                                              # ~60 % batch managed
    mard = _day(short_window["sap_mard"])
    mchb = _day(short_window["sap_mchb"])
    tot = mchb.assign(q=mchb["CLABS"].map(Decimal)).groupby(["MATNR", "WERKS", "LGORT"])["q"].sum()
    md = mard[mard["MATNR"].isin(batch)].assign(q=mard["LABST"].map(Decimal)).set_index(["MATNR", "WERKS", "LGORT"])["q"]
    common = tot.index.intersection(md.index)
    assert len(common) > 100
    assert all(tot[k] == md[k] for k in common)                              # MARD already holds the batch totals


def test_t6_sap_leading_zeros(short_window):
    mara = _day(short_window["sap_mara"])
    numeric = mara[mara["MATNR"].str.isdigit()]
    assert len(numeric) and (numeric["MATNR"].str.len() == 40).all() and numeric["MATNR"].str.startswith("0").all()
    assert (~mara["MATNR"].str.isdigit()).any()                              # alphanumeric ZIMP numbers stay as-is
    kna1 = _day(short_window["sap_kna1"])
    assert (kna1["KUNNR"].str.len() == 10).all() and kna1["KUNNR"].str.startswith("0").all()
    aufk = _day(short_window["sap_aufk"])
    assert (aufk["AUFNR"].str.len() == 12).all() and aufk["AUFNR"].str.startswith("0").all()


def test_t7_sap_price_unit(short_window):
    mbew = _day(short_window["sap_mbew"])
    assert {10, 100} <= set(mbew["PEINH"].astype(int))
    v = mbew[mbew["VPRSV"] == "V"]
    assert len(v) and (v["STPRS"] != v["VERPR"]).any()                       # moving-average price ≠ stale standard


def test_t8_oracle_lot_status_overrides_subinventory(quarantine_window):
    day = C.S2_QUARANTINE_START
    lots = _day(quarantine_window["ora_mtl_lot_numbers"], day)
    oq = _day(quarantine_window["ora_mtl_onhand_quantities_detail"], day)
    sub = _day(quarantine_window["ora_mtl_secondary_inventories"], day)
    quarantine = lots[(lots["_source_system"] == "ORA_INTL") & (lots["status_id"] == 21)]
    assert len(quarantine) > 10
    j = oq.merge(quarantine, on=["inventory_item_id", "organization_id", "lot_number"]).merge(
        sub, left_on=["subinventory_code", "organization_id"], right_on=["secondary_inventory_name", "organization_id"])
    assert len(j) and (j["status_id_y"] == 1).all()             # Active subinventory, Quarantine lot → lot wins
    assert lots["status_id"].isna().any()                        # most lots carry no lot status (subinventory applies)


def test_t9_vendor_owned_rows_only_ora_amer_rm(short_window):
    oq = _day(short_window["ora_mtl_onhand_quantities_detail"])
    vend = oq[oq["is_consigned"] == 1]
    assert len(vend) and set(vend["_source_system"]) == {"ORA_AMER"}
    items = _day(short_window["ora_mtl_system_items_b"])
    types = set(items[items["inventory_item_id"].isin(vend["inventory_item_id"])]["item_type"])
    assert types == {"P"}
    assert set(oq["is_consigned"]) == {1, 2}


def test_t10_sap_rt01_excluded_from_mrp(short_window):
    mard = _day(short_window["sap_mard"])
    rt = mard[mard["LGORT"] == "RT01"]
    assert len(rt) and (rt["DISKZ"] == "2").all()
    assert (mard[mard["LGORT"] != "RT01"]["DISKZ"] == "").all()
    assert (rt["LABST"].map(Decimal) > 0).any()


def test_lot_status_trap_location_copy_often_blank(short_window):
    li = _day(short_window["jde_f41021"])
    lm = _day(short_window["jde_f4108"])
    j = li.merge(lm, left_on=["_source_system", "LIITM", "LIMCU", "LILOTN"],
                 right_on=["_source_system", "IOITM", "IOMCU", "IOLOTN"])
    held = j[j["IOLOTS"] != ""]
    assert len(held) and (held["LILOTS"] == "").any()            # lot master wins over the stale location copy
    assert np.isin(held["IOLOTS"].unique(), ["Q", "I", "H", "R", "M"]).all()

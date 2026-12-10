"""Per-ERP encoders: the truth state of one day → that ERP's own tables, stored the way the ERP stores them
(model/sources.yml). Every trap T1–T10 of contracts/synthetic_spec.md is introduced here:

  T1  JDE business units are right-justified CHAR(12)            (_mcu)
  T2  JDE_EMEA quantities carry 2 implied decimals                   (_jde_qty)
  T3  JDE unit cost ×10⁴; consignment branches only have cost level 1 (blank COMCU)
  T4  JDE lot expiry is Julian CYYDDD, 0 = none                    (julian)
  T5  SAP batch-managed stock is in MARD (totals) AND MCHB (batches)
  T6  SAP MATNR / KUNNR / AUFNR carry leading zeros                (_matnr, _kunnr, _aufnr)
  T7  SAP MBEW.PEINH = 10 / 100 for low-value RM
  T8  Oracle lot material status overrides the subinventory status
  T9  Oracle vendor-owned consigned rows (is_consigned = 1)
  T10 SAP storage location RT01 with DISKZ = '2'
Quantities/costs are exact: decimals are emitted as strings with the column's scale (no float formatting).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import constants as C
from .master import FRANCHISE_CODE, Master
from .sim import DayState, h

ORA_STATUS_ID = {"Active": 1, "QA Hold": 20, "Quarantine": 21, "Inspection": 22}
ORA_STATUS_OF = {"AVAILABLE": "Active", "HOLD": "QA Hold", "BLOCKED": "Quarantine", "QUALITY_INSPECTION": "Inspection"}
SAP_COL = {"AVAILABLE": "LABST", "NON_NETTABLE_LOCATION": "LABST", "QUALITY_INSPECTION": "INSME", "BLOCKED": "SPEME",
           "IN_TRANSIT": "UMLME", "RESTRICTED": "EINME", "RETURNS": "RETME"}
MARD_TO_MCHB = {"LABST": "CLABS", "INSME": "CINSM", "SPEME": "CSPEM", "UMLME": "CUMLM", "EINME": "CEINM",
                "RETME": "CRETM"}
MSKU_COL = {"AVAILABLE": "KULAB", "QUALITY_INSPECTION": "KUINS", "RESTRICTED": "KUEIN"}
JDE_LOT_STATUS_UDC = [("", "Approved / available"), ("Q", "Quality inspection (receipt)"),
                      ("I", "In inspection"), ("H", "Quality hold"), ("R", "Rejected"), ("M", "Material review board")]


# ------------------------------------------------------------------------------------------- value formatting
def fmt_scaled(values, scale_in: int, scale_out: int) -> list:
    """Exact decimal strings: ints in units of 10^-scale_in → text with ``scale_out`` decimals."""
    out = []
    for v in values:
        if v is None:
            out.append(None)
            continue
        v = int(v)
        if scale_out >= scale_in:
            v = v * 10 ** (scale_out - scale_in)
        else:
            div = 10 ** (scale_in - scale_out)
            if v % div:
                raise ValueError(f"{v} at scale {scale_in} is not representable with {scale_out} decimals")
            v //= div
        sign = "-" if v < 0 else ""
        a = abs(v)
        if scale_out == 0:
            out.append(f"{sign}{a}")
        else:
            q, r = divmod(a, 10 ** scale_out)
            out.append(f"{sign}{q}.{r:0{scale_out}d}")
    return out


def julian(day_num: int) -> int:
    if day_num < 0:
        return 0
    d = C.from_day(day_num)
    return (d.year - 1900) * 1000 + d.timetuple().tm_yday


def _mcu(code: str) -> str:
    return str(code).rjust(12)


def _matnr(item_id: str) -> str:
    return item_id.zfill(40) if item_id.isdigit() else item_id


def _kunnr(cid: str) -> str:
    return cid.zfill(10) if cid.isdigit() else cid


def _aufnr(n: int) -> str:
    return str(n).zfill(12)


def _ts(day_num: int) -> str | None:
    if day_num < 0:
        return None
    return f"{C.from_day(day_num).isoformat()}T00:00:00Z"


def _date(day_num: int):
    return None if day_num < 0 else C.from_day(day_num)


# ------------------------------------------------------------------------------------------- JD Edwards E1
def jde(m: Master, st: DayState, src: str) -> dict[str, pd.DataFrame]:
    dec = C.SOURCE_INFO[src][3]
    items = m.src_items[m.src_items["source"] == src]
    imitm = dict(zip(items["item_pos"], items["native_id"]))
    cust = m.src_customers[m.src_customers["source"] == src]
    orgs = m.orgs[m.orgs["source"] == src]
    companies = C.JDE_COMPANY[src]
    cons_co = companies[C.JDE_CONSIGNMENT_COMPANY_ORG[src]][0]
    fac_an8 = {o: 9000 + 10 * k + {"JDE_APAC": 100, "JDE_AMER": 200, "JDE_EMEA": 300}[src]
               for k, o in enumerate(orgs[orgs["org_type"] != "CONSIGNMENT"]["org"])}

    def q(milli):
        return [int(v) * (10 ** dec) // 1000 for v in milli]

    out: dict[str, pd.DataFrame] = {}
    out["jde_f4101"] = pd.DataFrame({
        "IMITM": items["native_id"].astype("int64").to_numpy(), "IMLITM": items["item_number"].to_numpy(),
        "IMDSC1": items["description"].str.slice(0, 30).to_numpy(), "IMSTKT": items["jde_stkt"].to_numpy(),
        "IMGLPT": items["jde_glpt"].to_numpy(), "IMUOM1": items["uom"].to_numpy(),
        "IMLOTS": np.where(items["lot_controlled"], "1", ""), "IMSRP1": items["franchise"].map(FRANCHISE_CODE).to_numpy()})

    bu = []
    for o in orgs.itertuples():
        if o.org_type == "CONSIGNMENT":
            an8 = int(cust[cust["cust_pos"] == o.cust_pos]["native_id"].iloc[0])
            bu.append((_mcu(o.org), o.org_name[:30], cons_co, an8, "CSG", "IS"))
        else:
            bu.append((_mcu(o.org), o.org_name[:30], companies[o.org][0], fac_an8[o.org],
                       "PLT" if o.org_type == "PLANT" else "DC", "IS"))
    for o, (co, _n, _c) in sorted(companies.items()):   # administrative (non-inventory) business units
        bu.append((_mcu(f"{o}ADM"), f"{o} administration"[:30], co, 0, "", "BS"))
    out["jde_f0006"] = pd.DataFrame(bu, columns=["MCMCU", "MCDL01", "MCCO", "MCAN8", "MCRP01", "MCSTYL"])
    out["jde_f0010"] = pd.DataFrame([(co, name, cur) for _o, (co, name, cur) in sorted(companies.items())],
                                    columns=["CCCO", "CCNAME", "CCCRCD"])

    ab = [(int(c.native_id), c.name, "C") for c in cust.itertuples()]
    ab += [(an8, orgs[orgs["org"] == o]["org_name"].iloc[0], "F") for o, an8 in fac_an8.items()]
    ab += [(8000 + k, f"Orthova supplier {k + 1:02d}", "V") for k in range(4)]
    out["jde_f0101"] = pd.DataFrame(ab, columns=["ABAN8", "ABALPH", "ABAT1"])
    addr = [(int(c.native_id), c.city, c.country) for c in cust.itertuples()]
    addr += [(an8, orgs[orgs["org"] == o]["city"].iloc[0], orgs[orgs["org"] == o]["country"].iloc[0])
             for o, an8 in fac_an8.items()]
    out["jde_f0116"] = pd.DataFrame(addr, columns=["ALAN8", "ALCTY1", "ALCTR"])
    out["jde_f0005_lot_status"] = pd.DataFrame([("41", "L", k, d) for k, d in JDE_LOT_STATUS_UDC],
                                               columns=["DRSY", "DRRT", "DRKY", "DRDL01"])

    cost = m.costs[m.costs["source"] == src]
    lvl1 = m.jde_level1[m.jde_level1["source"] == src]
    rows = [(imitm[r.item_pos], " " * 12, "07", int(r.councs), "I") for r in lvl1.itertuples()]
    for r in cost.itertuples():
        rows.append((imitm[r.item_pos], _mcu(r.org), "07", int(r.councs), "I"))
        if h(src, r.org, r.item_pos, "02") % 10 < 3:     # weighted-average ledger rows (not the standard)
            rows.append((imitm[r.item_pos], _mcu(r.org), "02", int(r.councs) * (95 + h(r.item_pos) % 11) // 100, "I"))
    out["jde_f4105"] = pd.DataFrame(rows, columns=["COITM", "COMCU", "COLEDG", "COUNCS", "COCSIN"])

    S = st.slices[st.slices["source"] == src]
    lots = S[S["lot"] != ""].drop_duplicates(["org", "item_pos", "lot"])
    out["jde_f4108"] = pd.DataFrame({
        "IOITM": [imitm[p] for p in lots["item_pos"]], "IOMCU": [_mcu(o) for o in lots["org"]],
        "IOLOTN": lots["lot"].to_numpy(), "IOLOTS": lots["code"].to_numpy(),
        "IOMMEJ": np.array([julian(e) for e in lots["expiry"]], dtype=np.int32)})

    pbin = []
    lilots = []
    for r in S.itertuples():
        if r.holding == "C" or r.kind == "B":
            pbin.append("P")
        else:
            k = h(src, r.org, r.item_pos, "P")
            primary = f"{'ABCDEF'[k % 6]}-{k % 40 + 1:02d}-{(k // 40) % 9 + 1:02d}"
            pbin.append("P" if r.loc == primary else "S")
        if r.lot == "":
            lilots.append(r.code)
        else:   # the lot master is authoritative; the location copy is often left blank
            lilots.append(r.code if h(r.lot) % 10 < 7 else "")
    avail = (S["status"].to_numpy() == "AVAILABLE") & (S["holding"].to_numpy() == "I") & (S["qty"].to_numpy() > 0)
    units = S["qty"].to_numpy() // 1000
    hcom = np.where(avail, np.minimum(units, np.array([h(s, "H") % 4 for s in S["sid"]])), 0) * 1000
    pcom = np.where(avail, np.minimum(units, np.array([h(s, "S") % 6 for s in S["sid"]])), 0) * 1000
    out["jde_f41021"] = pd.DataFrame({
        "LIITM": [imitm[p] for p in S["item_pos"]], "LIMCU": [_mcu(o) for o in S["org"]],
        "LILOCN": S["loc"].to_numpy(), "LILOTN": S["lot"].to_numpy(), "LIPBIN": pbin, "LILOTS": lilots,
        "LIPQOH": np.array(q(S["qty"]), dtype=np.int64), "LIHCOM": np.array(q(hcom), dtype=np.int64),
        "LIPCOM": np.array(q(pcom), dtype=np.int64)})

    O = st.orders[st.orders["source"] == src]
    eff = C.day_num(st.day)
    base = {"JDE_APAC": 4100000, "JDE_AMER": 5100000, "JDE_EMEA": 6100000}[src]
    wasrst = []
    for r in O.itertuples():
        if r.closed >= 0:
            wasrst.append("99" if r.deleted else "95")
        elif r.released > eff:
            wasrst.append("10")
        else:
            wasrst.append("45" if r.on_hold else "40")
    out["jde_f4801"] = pd.DataFrame({
        "WADOCO": (O["order_no"].to_numpy() + base).astype(np.int64), "WAITM": [imitm[p] for p in O["item_pos"]],
        "WAMCU": [_mcu(o) for o in O["org"]], "WASRST": wasrst,
        "WAUORG": np.array(q(O["qty"]), dtype=np.int64), "WASOQS": np.array(q(O["done"]), dtype=np.int64),
        "WASOCN": np.array(q(O["scrap"]), dtype=np.int64)})
    return out


# ------------------------------------------------------------------------------------------- Oracle EBS
def oracle(m: Master, st: DayState, src: str) -> dict[str, pd.DataFrame]:
    items = m.src_items[m.src_items["source"] == src]
    iid = dict(zip(items["item_pos"], items["native_id"]))
    org_id = C.ORA_ORG_IDS[src]
    cust = m.src_customers[m.src_customers["source"] == src]
    out: dict[str, pd.DataFrame] = {}

    S = st.slices[st.slices["source"] == src]
    rows = []
    for r in S.itertuples():
        loc_id = 10000 + h(src, r.org, r.loc, r.item_pos) % 90000
        lot = r.lot if r.lot else None
        q = int(r.qty)
        # Oracle keeps one on-hand row per receipt: some positions are spread over two detail rows.
        if q >= 2000 and h(r.sid, "split") % 4 == 0:
            q1 = (q * 2 // 5) // r.step * r.step
            parts = [q1, q - q1] if q1 > 0 else [q]
        else:
            parts = [q]
        for k, part in enumerate(parts):
            rows.append((int(r.sid) * 10 + k, iid[r.item_pos], org_id[r.org], r.loc, loc_id, lot, part, 2))
    V = st.vendor if src == "ORA_AMER" else st.vendor.iloc[0:0]
    for r in V.itertuples():
        rows.append((900000000 + int(r.vid) * 10, iid[r.item_pos], org_id[r.org], r.loc,
                     10000 + h(src, r.org, r.loc, r.item_pos) % 90000, r.lot if r.lot else None, int(r.qty), 1))
    moqd = pd.DataFrame(rows, columns=["onhand_quantities_id", "inventory_item_id", "organization_id",
                                       "subinventory_code", "locator_id", "lot_number", "q", "is_consigned"])
    uom = dict(zip(items["native_id"], items["uom"]))
    moqd["primary_transaction_quantity"] = fmt_scaled(moqd["q"], 3, 4)
    moqd["transaction_uom_code"] = moqd["inventory_item_id"].map(uom)
    out["ora_mtl_onhand_quantities_detail"] = moqd.drop(columns=["q"])

    sub = m.oracle_subinv[m.oracle_subinv["source"] == src]
    out["ora_mtl_secondary_inventories"] = pd.DataFrame({
        "secondary_inventory_name": sub["subinv"].to_numpy(), "organization_id": [org_id[o] for o in sub["org"]],
        "description": sub["description"].to_numpy(), "availability_type": sub["availability"].astype("int32").to_numpy(),
        "asset_inventory": np.ones(len(sub), dtype=np.int32),
        "status_id": [ORA_STATUS_ID[s] for s in sub["status_code"]], "attribute1": sub["attribute1"].to_numpy(),
        "attribute2": sub["attribute2"].to_numpy()})
    out["ora_mtl_material_statuses_b"] = pd.DataFrame(
        [(sid, code, 1 if code == "Active" else 2, "Y") for code, sid in ORA_STATUS_ID.items()],
        columns=["status_id", "status_code", "availability_type", "enabled_flag"])

    lots = S[S["lot"] != ""].drop_duplicates(["org", "item_pos", "lot"])
    lot_rows = [(iid[r.item_pos], org_id[r.org], r.lot, _ts(r.expiry),
                 ORA_STATUS_ID[ORA_STATUS_OF[r.lotst]] if r.lotst else None) for r in lots.itertuples()]
    lot_rows += [(iid[r.item_pos], org_id[r.org], r.lot, None, None) for r in V.itertuples() if r.lot]
    out["ora_mtl_lot_numbers"] = pd.DataFrame(lot_rows, columns=["inventory_item_id", "organization_id", "lot_number",
                                                                 "expiration_date", "status_id"])

    msi = []
    for it in items.itertuples():
        shelf = int(round((it.shelf_lo + it.shelf_hi) / 2 * 365)) if it.shelf_hi else 0
        for org in sorted(org_id):
            msi.append((it.native_id, org_id[org], it.item_number, it.description[:240], it.ora_item_type, it.uom,
                        2 if it.lot_controlled else 1, shelf, FRANCHISE_CODE[it.franchise]))
    out["ora_mtl_system_items_b"] = pd.DataFrame(msi, columns=[
        "inventory_item_id", "organization_id", "segment1", "description", "item_type", "primary_uom_code",
        "lot_control_code", "shelf_life_days", "attribute3"])

    cost = m.costs[m.costs["source"] == src]
    crow = []
    for r in cost.itertuples():
        crow.append((iid[r.item_pos], org_id[r.org], 1, int(r.item_cost_e6)))
        if h(src, r.org, r.item_pos, "avg") % 10 < 3:     # average cost type rows (not the frozen standard)
            crow.append((iid[r.item_pos], org_id[r.org], 2, int(r.item_cost_e6) * (90 + h(r.item_pos) % 21) // 100))
    cdf = pd.DataFrame(crow, columns=["inventory_item_id", "organization_id", "cost_type_id", "c"])
    cdf["item_cost"] = fmt_scaled(cdf["c"], 6, 6)
    out["ora_cst_item_costs"] = cdf.drop(columns=["c"])

    led = C.ORA_LEDGERS[src]
    out["ora_org_organization_definitions"] = pd.DataFrame(
        [(org_id[o], o, name, led[o][0]) for (o, name, *_rest) in C.ORGS[src]],
        columns=["organization_id", "organization_code", "organization_name", "set_of_books_id"])
    out["ora_gl_ledgers"] = pd.DataFrame(sorted({(v[0], v[1], v[2]) for v in led.values()}),
                                         columns=["ledger_id", "name", "currency_code"])
    out["ora_hz_cust_accounts"] = pd.DataFrame({
        "cust_account_id": cust["account_id"].astype("int64").to_numpy(),
        "party_id": cust["party_id"].astype("int64").to_numpy(),
        "account_number": cust["source_customer_id"].to_numpy(), "status": ["A"] * len(cust)})
    out["ora_hz_parties"] = pd.DataFrame({
        "party_id": cust["party_id"].astype("int64").to_numpy(), "party_name": cust["name"].to_numpy(),
        "city": cust["city"].to_numpy(), "country": cust["country"].to_numpy()})

    O = st.orders[st.orders["source"] == src]
    eff = C.day_num(st.day)
    stype = []
    for r in O.itertuples():
        if r.closed >= 0:
            stype.append(7 if r.deleted else (12 if r.closed < eff - 4 else 4))
        elif r.released > eff:
            stype.append(1)
        else:
            stype.append(6 if r.on_hold else 3)
    base = {"ORA_INTL": 700000, "ORA_AMER": 800000}[src]
    out["ora_wip_discrete_jobs"] = pd.DataFrame({
        "wip_entity_id": (O["order_no"].to_numpy() + base).astype(np.int64),
        "organization_id": [org_id[o] for o in O["org"]], "primary_item_id": [iid[p] for p in O["item_pos"]],
        "status_type": np.array(stype, dtype=np.int32), "start_quantity": fmt_scaled(O["qty"], 3, 4),
        "quantity_completed": fmt_scaled(O["done"], 3, 4), "quantity_scrapped": fmt_scaled(O["scrap"], 3, 4)})
    return out


# ------------------------------------------------------------------------------------------- SAP S/4HANA
def sap(m: Master, st: DayState, src: str = "SAP_S4") -> dict[str, pd.DataFrame]:
    items = m.src_items[m.src_items["source"] == src]
    matnr = {p: _matnr(i) for p, i in zip(items["item_pos"], items["source_item_id"])}
    batch = dict(zip(items["item_pos"], items["batch_managed"]))
    plants = [o[0] for o in C.ORGS[src]]
    cust = m.src_customers[m.src_customers["source"] == src]
    kunnr = {int(c.cust_pos): _kunnr(c.source_customer_id) for c in cust.itertuples()}
    out: dict[str, pd.DataFrame] = {}

    out["sap_mara"] = pd.DataFrame({"MATNR": [matnr[p] for p in items["item_pos"]],
                                    "MTART": items["sap_mtart"].to_numpy(), "MEINS": items["uom"].to_numpy(),
                                    "MATKL": items["franchise"].map(FRANCHISE_CODE).to_numpy()})
    makt = [(matnr[r.item_pos], "E", r.description[:40]) for r in items.itertuples()]
    makt += [(matnr[r.item_pos], "D", ("DE " + r.description)[:40]) for r in items.itertuples() if h(r.item_pos) % 10 < 3]
    out["sap_makt"] = pd.DataFrame(makt, columns=["MATNR", "SPRAS", "MAKTX"])
    out["sap_marc"] = pd.DataFrame([(matnr[p], w, "X" if batch[p] else "") for p in items["item_pos"] for w in plants],
                                   columns=["MATNR", "WERKS", "XCHPF"])

    S = st.slices[st.slices["source"] == src]
    internal = S[S["holding"] == "I"].copy()
    internal["col"] = internal["status"].map(SAP_COL)
    if internal["col"].isna().any():
        raise ValueError(f"SAP slice with a status that has no stock-type column: {internal[internal['col'].isna()]['status'].unique()}")
    mard_cols = ["LABST", "INSME", "SPEME", "UMLME", "EINME", "RETME"]
    piv = internal.pivot_table(index=["item_pos", "org", "loc", "lot"], columns="col", values="qty", aggfunc="sum",
                               fill_value=0).reindex(columns=mard_cols, fill_value=0).reset_index()
    mard = piv.groupby(["item_pos", "org", "loc"], sort=True)[mard_cols].sum().reset_index()
    # zero rows: storage-location records that exist with no stock
    extra = []
    have = set(zip(mard["item_pos"], mard["org"]))
    for p in items["item_pos"]:
        for w in plants:
            if (p, w) not in have and h(src, p, w, "z") % 10 == 0:
                extra.append({"item_pos": p, "org": w, "loc": "0001", **{c: 0 for c in mard_cols}})
    if extra:
        mard = pd.concat([mard, pd.DataFrame(extra)], ignore_index=True)
    mard = mard.sort_values(["item_pos", "org", "loc"], kind="mergesort")
    md = pd.DataFrame({"MATNR": [matnr[p] for p in mard["item_pos"]], "WERKS": mard["org"].to_numpy(),
                       "LGORT": mard["loc"].to_numpy()})
    for c in mard_cols:
        md[c] = fmt_scaled(mard[c], 3, 3)
    md["DISKZ"] = np.where(mard["loc"].to_numpy() == "RT01", "2", "")
    out["sap_mard"] = md

    bat = piv[piv["lot"] != ""]
    mc = pd.DataFrame({"MATNR": [matnr[p] for p in bat["item_pos"]], "WERKS": bat["org"].to_numpy(),
                       "LGORT": bat["loc"].to_numpy(), "CHARG": bat["lot"].to_numpy()})
    for c in mard_cols:
        mc[MARD_TO_MCHB[c]] = fmt_scaled(bat[c], 3, 3)
    out["sap_mchb"] = mc

    lots = S[S["lot"] != ""].drop_duplicates(["item_pos", "lot"])
    out["sap_mch1"] = pd.DataFrame({"MATNR": [matnr[p] for p in lots["item_pos"]], "CHARG": lots["lot"].to_numpy(),
                                    "VFDAT": [_date(e) for e in lots["expiry"]],
                                    "HSDAT": [_date(c) for c in lots["created"]]})

    cons = S[S["holding"] == "C"].copy()
    cons["col"] = cons["status"].map(MSKU_COL)
    if cons["col"].isna().any():
        raise ValueError("SAP consignment slice with a status MSKU cannot hold")
    kcols = ["KULAB", "KUINS", "KUEIN"]
    kp = cons.pivot_table(index=["item_pos", "org", "lot", "cust_pos"], columns="col", values="qty", aggfunc="sum",
                          fill_value=0).reindex(columns=kcols, fill_value=0).reset_index()
    ms = pd.DataFrame({"MATNR": [matnr[p] for p in kp["item_pos"]], "WERKS": kp["org"].to_numpy(),
                       "CHARG": kp["lot"].to_numpy(), "SOBKZ": ["W"] * len(kp),
                       "KUNNR": [kunnr[int(c)] for c in kp["cust_pos"]]})
    for c in kcols:
        ms[c] = fmt_scaled(kp[c], 3, 3)
    out["sap_msku"] = ms

    cost = m.costs[m.costs["source"] == src]
    out["sap_mbew"] = pd.DataFrame({
        "MATNR": [matnr[p] for p in cost["item_pos"]], "BWKEY": cost["org"].to_numpy(), "BWTAR": [""] * len(cost),
        "VPRSV": cost["vprsv"].to_numpy(), "STPRS": fmt_scaled(cost["stprs_c"], 2, 2),
        "VERPR": fmt_scaled(cost["verpr_c"], 2, 2), "PEINH": cost["peinh"].astype("int32").to_numpy()})
    out["sap_t001w"] = pd.DataFrame([(o, name, o, country) for (o, name, _t, _c, country, _city) in C.ORGS[src]],
                                    columns=["WERKS", "NAME1", "BWKEY", "LAND1"])
    out["sap_t001k"] = pd.DataFrame([(w, C.SAP_COMPANY[w][0]) for w in plants], columns=["BWKEY", "BUKRS"])
    out["sap_t001"] = pd.DataFrame(sorted({C.SAP_COMPANY[w] for w in plants}), columns=["BUKRS", "BUTXT", "WAERS"])
    out["sap_kna1"] = pd.DataFrame({"KUNNR": [kunnr[int(c)] for c in cust["cust_pos"]], "NAME1": cust["name"].to_numpy(),
                                    "ORT01": cust["city"].to_numpy(), "LAND1": cust["country"].to_numpy()})

    O = st.orders[st.orders["source"] == src]
    eff = C.day_num(st.day)
    aufnr = [_aufnr(1000000 + n) for n in O["order_no"]]
    rel = (O["released"].to_numpy() <= eff) | (O["closed"].to_numpy() >= 0)
    closed = O["closed"].to_numpy() >= 0
    deleted = O["deleted"].to_numpy()
    out["sap_aufk"] = pd.DataFrame({
        "AUFNR": aufnr, "AUTYP": ["10"] * len(O), "WERKS": O["org"].to_numpy(),
        "PHAS1": np.where(rel, "X", ""), "PHAS2": np.where(closed & ~deleted, "X", ""),
        "PHAS3": np.where(closed & (deleted | (O["closed"].to_numpy() < eff - 4)), "X", ""),
        "LOEKZ": np.where(deleted, "X", "")})
    out["sap_afpo"] = pd.DataFrame({
        "AUFNR": aufnr, "POSNR": ["0001"] * len(O), "MATNR": [matnr[p] for p in O["item_pos"]],
        "PWERK": O["org"].to_numpy(), "PSMNG": fmt_scaled(O["qty"], 3, 3), "WEMNG": fmt_scaled(O["done"], 3, 3),
        "PSAMG": fmt_scaled(O["scrap"], 3, 3)})
    return out


def encode_day(m: Master, st: DayState, sources: list[str]) -> dict[str, dict[str, pd.DataFrame]]:
    """{source: {table: DataFrame}} for every source whose extract exists on ``st.day``."""
    out = {}
    for src in sources:
        plat = C.PLATFORM[src]
        out[src] = jde(m, st, src) if plat == "JDE_E1" else oracle(m, st, src) if plat == "ORACLE_EBS" else sap(m, st, src)
    return out


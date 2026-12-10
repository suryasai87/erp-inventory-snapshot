"""Expected fact rows computed DIRECTLY from the simulation's truth state — never from bronze, never with the
pipeline's decoding SQL. ``verify.py`` compares the live gold fact to this.

Arithmetic is exact integer arithmetic: quantities in milli-units, unit cost in micro-units of local currency,
FX in 1e-8 USD; a position's USD value is ``qty × cost × fx`` rounded half-up (away from zero) to cents — the
same single rounding the silver layer applies to an exact DECIMAL(37,18) product.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import constants as C
from .sim import DayState, Simulation, extract_exists

STATUS_COLUMN = {s: f"{s.lower()}_qty" for s in C.STOCK_STATUSES}
FACT_KEY = ["snapshot_date", "source_system", "customer_key", "item_key", "inventory_category"]
QTY_COLS = ["on_hand_qty", "nettable_qty", "non_nettable_qty"] + [STATUS_COLUMN[s] for s in C.STOCK_STATUSES] + \
    ["expiring_30d_qty"]
VALUE_COLS = ["on_hand_value_usd", "nettable_value_usd", "non_nettable_value_usd"]


@dataclass
class RuleSet:
    """Governed nettable rules: {version: {(source, holding_type, stock_status): is_nettable}} + effective_from."""
    rules: dict[int, dict[tuple[str, str, str], bool]]
    effective_from: dict[int, dt.date]

    def version_for(self, day: dt.date) -> int:
        live = [v for v, f in self.effective_from.items() if f <= day]
        if not live:
            raise ValueError(f"no nettable rule version is in force on {day}")
        return max(live)

    @classmethod
    def default(cls) -> "RuleSet":
        r = {(s, h, st): st == "AVAILABLE" for s in C.SOURCES for h in C.HOLDING_TYPES for st in C.STOCK_STATUSES}
        return cls({1: r}, {1: C.SIM_START})


def default_rule_rows() -> list[dict]:
    """Rule version 1: AVAILABLE is nettable for both holding types; every other status is not."""
    out = []
    for s in C.SOURCES:
        for h in C.HOLDING_TYPES:
            for st in C.STOCK_STATUSES:
                nett = st == "AVAILABLE"
                out.append({"source_system": s, "holding_type": h, "stock_status": st, "is_nettable": nett,
                            "rationale": ("Unrestricted, owned stock is MRP-nettable supply" if nett else
                                          f"{st.replace('_', ' ').title()} stock is not usable supply until released")})
    return out


class Lookups:
    """Master-data lookups the oracle needs (from the simulation's master, i.e. the truth)."""

    def __init__(self, sim: Simulation):
        m = sim.m
        si = m.src_items
        self.item = si.set_index(["source", "item_pos"])
        self.cust = m.src_customers.set_index(["source", "cust_pos"])
        org_cur = {(r.source, r.org): r.currency for r in m.orgs.itertuples()}
        self.org_currency = org_cur
        cost = {(r.source, r.org, r.item_pos): int(r.cost_micro) for r in m.costs.itertuples()}
        self.cost = cost
        self.level1 = {(r.source, r.item_pos): int(r.cost_micro) for r in m.jde_level1.itertuples()}


def _round_cents(num: np.ndarray) -> np.ndarray:
    """object array of exact ints in 1e-17 USD → int cents, half away from zero."""
    out = np.empty(len(num), dtype=np.int64)
    unit = 10 ** 15
    for i, v in enumerate(num):
        a = abs(int(v))
        q, r = divmod(a, unit)
        if 2 * r >= unit:
            q += 1
        out[i] = q if v >= 0 else -q
    return out


def positions(state: DayState, lk: Lookups, snapshot_date: dt.date, fx_e8: dict[str, int]) -> pd.DataFrame:
    """Atomic positions (stock slices + open-order WIP) of a source-day extract, conformed, for ``snapshot_date``."""
    S = state.slices
    d = C.day_num(snapshot_date)
    eff = C.day_num(state.day)
    if len(S):
        st = np.where((S["expiry"].to_numpy() >= 0) & (S["expiry"].to_numpy() < d), "EXPIRED",
                      S["status"].to_numpy())
        pos = pd.DataFrame({
            "source_system": S["source"].to_numpy(), "org": S["org"].to_numpy(), "item_pos": S["item_pos"].to_numpy(),
            "lot": S["lot"].to_numpy(), "expiry": S["expiry"].to_numpy(), "holding": S["holding"].to_numpy(),
            "cust_pos": S["cust_pos"].to_numpy(), "stock_status": st, "qty": S["qty"].to_numpy().astype(np.int64),
        })
    else:
        pos = pd.DataFrame(columns=["source_system", "org", "item_pos", "lot", "expiry", "holding", "cust_pos",
                                    "stock_status", "qty"])
    O = state.orders
    counted = []
    for r in O.itertuples():
        plat = C.PLATFORM[r.source]
        open_ = r.closed < 0 or r.closed > eff
        if plat == "JDE_E1":
            ok = open_
        else:
            ok = open_ and r.released <= eff and not r.deleted
        inproc = r.qty - r.done - r.scrap
        if ok and inproc > 0:
            counted.append({"source_system": r.source, "org": r.org, "item_pos": r.item_pos, "lot": "", "expiry": -1,
                            "holding": "I", "cust_pos": -1, "stock_status": "WIP_IN_PROCESS", "qty": int(inproc)})
    if counted:
        pos = pd.concat([pos, pd.DataFrame(counted)], ignore_index=True)
    pos["is_wip_order"] = pos["stock_status"] == "WIP_IN_PROCESS"
    return _enrich(pos, lk, fx_e8)


def _enrich(pos: pd.DataFrame, lk: Lookups, fx_e8: dict[str, int]) -> pd.DataFrame:
    keys = list(zip(pos["source_system"], pos["item_pos"]))
    it = lk.item.loc[keys]
    pos["item_key"] = [f"{s}|{i}" for s, i in zip(pos["source_system"], it["source_item_id"].to_numpy())]
    pos["global_item_id"] = it["global_item_id"].to_numpy()
    pos["uom"] = it["uom"].to_numpy()
    pos["inventory_category"] = np.where(pos["is_wip_order"], "WIP", it["category"].to_numpy())
    cust_ids = []
    gcs = []
    for s, h, c in zip(pos["source_system"], pos["holding"], pos["cust_pos"]):
        if h == "I":
            cust_ids.append(f"{s}|INTERNAL")
            gcs.append(None)
        elif c < 0:
            cust_ids.append(f"{s}|UNRESOLVED")
            gcs.append(None)
        else:
            row = lk.cust.loc[(s, int(c))]
            cust_ids.append(f"{s}|{row['source_customer_id']}")
            gcs.append(row["global_customer_id"])
    pos["customer_key"] = cust_ids
    pos["global_customer_id"] = gcs
    pos["holding_type"] = np.where(pos["holding"] == "C", "CUSTOMER_CONSIGNMENT", "INTERNAL")
    costs = []
    curs = []
    for s, o, p in zip(pos["source_system"], pos["org"], pos["item_pos"]):
        if C.PLATFORM[s] == "JDE_E1" and str(o).startswith("CSG"):
            costs.append(lk.level1[(s, int(p))])
        else:
            costs.append(lk.cost[(s, o, int(p))])
        curs.append(lk.org_currency[(s, o)])
    pos["cost_micro"] = np.array(costs, dtype=np.int64)
    pos["currency"] = curs
    fx = np.array([fx_e8[c] for c in curs], dtype=object)
    num = pos["qty"].to_numpy().astype(object) * pos["cost_micro"].to_numpy().astype(object) * fx
    pos["value_cents"] = _round_cents(num)
    return pos


def fact_for_day(pos: pd.DataFrame, snapshot_date: dt.date, rules: RuleSet,
                 effective: dict[str, dt.date]) -> pd.DataFrame:
    """Aggregate atomic positions to the fact grain under the rule version in force on ``snapshot_date``."""
    v = rules.version_for(snapshot_date)
    rs = rules.rules[v]
    d = C.day_num(snapshot_date)
    p = pos.copy()
    p["nettable"] = [bool(rs.get((s, h, st), False)) for s, h, st in
                     zip(p["source_system"], p["holding_type"], p["stock_status"])]
    p["q_nett"] = np.where(p["nettable"], p["qty"], 0)
    p["v_nett"] = np.where(p["nettable"], p["value_cents"], 0)
    p["q_exp30"] = np.where(p["nettable"] & (p["expiry"] > d) & (p["expiry"] <= d + 30), p["qty"], 0)
    for s in C.STOCK_STATUSES:
        p[STATUS_COLUMN[s]] = np.where(p["stock_status"] == s, p["qty"], 0)
    p["lot_key"] = np.where(p["lot"] != "", p["lot"], None)
    g = p.groupby(["source_system", "customer_key", "item_key", "inventory_category"], sort=True, dropna=False)
    agg = g.agg(holding_type=("holding_type", "first"), global_customer_id=("global_customer_id", "first"),
                global_item_id=("global_item_id", "first"), uom=("uom", "first"), on_hand_qty=("qty", "sum"),
                nettable_qty=("q_nett", "sum"), expiring_30d_qty=("q_exp30", "sum"),
                on_hand_value_usd=("value_cents", "sum"), nettable_value_usd=("v_nett", "sum"),
                lot_count=("lot_key", "nunique"), position_count=("qty", "size"),
                **{STATUS_COLUMN[s]: (STATUS_COLUMN[s], "sum") for s in C.STOCK_STATUSES}).reset_index()
    agg["non_nettable_qty"] = agg["on_hand_qty"] - agg["nettable_qty"]
    agg["non_nettable_value_usd"] = agg["on_hand_value_usd"] - agg["nettable_value_usd"]
    agg.insert(0, "snapshot_date", snapshot_date)
    agg["rule_version"] = v
    agg["effective_extract_date"] = agg["source_system"].map(effective)
    agg["is_carried_forward"] = agg["effective_extract_date"] < snapshot_date
    return agg


class Oracle:
    """Walk the simulation once and produce the expected fact (and DQ truths) for every date in a window."""

    def __init__(self, sim: Simulation | None = None):
        self.sim = sim or Simulation()
        self.lk = Lookups(self.sim)

    def run(self, start: dt.date, end: dt.date, rules: RuleSet | None = None, keep_positions: set | None = None,
            only: set | None = None):
        """Yield (snapshot_date, fact DataFrame, info dict) for every date in [start, end] (or just ``only``)."""
        rules = rules or RuleSet.default()
        window: list[DayState] = []          # last MAX_CARRY_FORWARD_DAYS + 1 states (effective-extract lookup)
        for state in self.sim.run(end):
            window.append(state)
            window = window[-(C.MAX_CARRY_FORWARD_DAYS + 1):]
            day = state.day
            if day < start or (only is not None and day not in only):
                continue
            parts = []
            effective: dict[str, dt.date] = {}
            missing: list[str] = []
            info = {"vendor_qty": {}, "negative": {}, "unresolved": {}, "positions": {}}
            for src in C.SOURCES:
                eff = next((w for w in reversed(window) if extract_exists(src, w.day)
                            and (day - w.day).days <= C.MAX_CARRY_FORWARD_DAYS), None)
                if eff is None:
                    missing.append(src)
                    continue
                effective[src] = eff.day
                sub = DayState(day=eff.day, slices=eff.slices[eff.slices["source"] == src],
                               orders=eff.orders[eff.orders["source"] == src], vendor=eff.vendor, fx_e8=state.fx_e8)
                pos = positions(sub, self.lk, day, state.fx_e8)
                parts.append(pos)
                info["negative"][src] = int((pos["qty"] < 0).sum())
                unres = pos[pos["customer_key"] == f"{src}|UNRESOLVED"]
                info["unresolved"][src] = (len(unres), int(unres["qty"].sum()))
                info["vendor_qty"][src] = int(eff.vendor["qty"].sum()) if src == "ORA_AMER" else 0
                info["positions"][src] = len(pos)
            pos_all = pd.concat(parts, ignore_index=True)
            fact = fact_for_day(pos_all, day, rules, effective)
            info["effective"] = effective
            info["missing"] = missing
            info["fx_e8"] = state.fx_e8
            if keep_positions is not None and day in keep_positions:
                info["position_frame"] = pos_all
            yield day, fact, info

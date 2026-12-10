"""Truth-state simulation: conformed inventory slices evolving day by day from SIM_START.

The truth is platform-neutral: every slice already carries its conformed stock status (except EXPIRED, which is a
function of the snapshot date), its holding type and customer, and its quantity in primary UOM (integer
milli-units). Encoders (``encode.py``) turn the state of a day into each ERP's own tables; the oracle
(``oracle.py``) turns it into the expected fact. Day N depends only on the seed and days < N.

Constraints the dynamics keep so that every ERP can represent the truth exactly:
  * a lot lives at exactly one stock point (one org); JDE / Oracle statuses of lot items are lot-level;
  * Oracle MRB / RTN / INSP subinventories hold non-lot items only (status = the subinventory's status);
  * SAP storage location RT01 never holds AVAILABLE stock (LABST there is NON_NETTABLE_LOCATION);
  * quantities are multiples of what the ERP can store (``constants.qty_step_milli``).
"""
from __future__ import annotations

import datetime as dt
import zlib
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import constants as C
from . import master as M

STATE_COLS = ["sid", "sp", "source", "org", "loc", "item_pos", "lot", "expiry", "holding", "cust_pos", "status",
              "code", "lotst", "release", "remove", "qty", "step", "created", "kind"]
ORDER_COLS = ["oid", "source", "org", "item_pos", "order_no", "qty", "done", "scrap", "opened", "released",
              "closed", "on_hold", "deleted"]
KEY = ["source", "org", "loc", "item_pos", "lot", "holding", "cust_pos", "status", "kind"]


def h(*parts) -> int:
    return zlib.crc32("|".join(str(p) for p in parts).encode())


@dataclass
class DayState:
    day: dt.date
    slices: pd.DataFrame
    orders: pd.DataFrame
    vendor: pd.DataFrame
    fx_e8: dict[str, int]


class Simulation:
    """``Simulation().run(until)`` yields a ``DayState`` for every day from SIM_START to ``until``."""

    def __init__(self, seed: int = C.SEED):
        self.rng = np.random.default_rng(seed)
        self.m = M.build(self.rng)
        si = self.m.src_items
        self._item = {(r.source, r.item_pos): r for r in si.itertuples()}
        self.fx = {c: float(r) for c, r in C.BASE_FX.items()}
        self._next_sid = 1
        self._lot_seq = {s: 0 for s in C.SOURCES}
        self._order_seq = {s: 0 for s in C.SOURCES}
        sp = self.m.stock_points
        self.sp = sp.set_index("sp")
        self.sp["lotc"] = [bool(self._item[(s, p)].lot_controlled) for s, p in zip(self.sp["source"], self.sp["item_pos"])]
        self.sp["is_rm_lot_apac"] = [(s == "JDE_APAC" and self._item[(s, p)].category == "RM"
                                      and bool(self._item[(s, p)].lot_controlled))
                                     for s, p in zip(self.sp["source"], self.sp["item_pos"])]
        sc = self.m.src_customers
        self._kunnr = {(r.source, r.cust_pos): r.source_customer_id for r in sc.itertuples()}
        self._order_items = {src: si[(si["source"] == src) & (si["kind"].isin(["implant", "kit", "wip"]))]["item_pos"]
                             .to_numpy() for src in C.SOURCES}
        self._bf_items = si[(si["source"] == "JDE_AMER") & (~si["lot_controlled"])
                            & (si["category"].isin(["RM", "WIP"]))]["item_pos"].to_numpy()
        self.day = C.SIM_START
        self.state = self._initial_state()
        self.orders = self._initial_orders()
        self.vendor = self._initial_vendor()

    # ------------------------------------------------------------------------------------------- helpers
    def _item_attr(self, source: str, item_pos: int):
        return self._item[(source, int(item_pos))]

    def _step(self, source: str, item_pos: int) -> int:
        return C.qty_step_milli(source, self._item_attr(source, item_pos).uom)

    def _round(self, source: str, item_pos: int, milli: float, minimum: bool = True) -> int:
        st = self._step(source, item_pos)
        q = int(round(milli / st)) * st
        return max(st, q) if minimum else q

    def _new_lot(self, source: str, day: dt.date) -> str:
        self._lot_seq[source] += 1
        n = self._lot_seq[source]
        plat = C.PLATFORM[source]
        if plat == "JDE_E1":
            return f"L{day:%y}{day.timetuple().tm_yday:03d}-{n:05d}"
        if plat == "ORACLE_EBS":
            return f"B{day:%y}{n:06d}"
        return f"{2600000000 + n:010d}"

    def _expiry(self, it, day: dt.date, mfg_back: int) -> int:
        if not it.shelf_hi:
            return -1
        years = float(self.rng.uniform(it.shelf_lo, it.shelf_hi))
        return C.day_num(day) - mfg_back + int(round(years * 365))

    def _loc_internal(self, source: str, org: str, it, sp_id: int, secondary: bool) -> str:
        plat = C.PLATFORM[source]
        if plat == "JDE_E1":
            k = h(source, org, it.item_pos, "S" if secondary else "P")
            return f"{'ABCDEF'[k % 6]}-{k % 40 + 1:02d}-{(k // 40) % 9 + 1:02d}"
        if plat == "ORACLE_EBS":
            return "FGI" if it.category == "FG" else "STORES"
        return "0002" if secondary else "0001"

    def _slice(self, sp_id, source, org, loc, item_pos, lot, expiry, holding, cust_pos, status, code, qty,
               release=-1, lotst="", kind="S") -> dict:
        sid = self._next_sid
        self._next_sid += 1
        return {"sid": sid, "sp": sp_id, "source": source, "org": org, "loc": loc, "item_pos": int(item_pos),
                "lot": lot, "expiry": int(expiry), "holding": holding, "cust_pos": int(cust_pos), "status": status,
                "code": code, "lotst": lotst, "release": int(release), "remove": -1, "qty": int(qty),
                "step": self._step(source, item_pos), "created": C.day_num(self.day), "kind": kind}

    def _consignment_loc(self, source: str, org: str, cust_pos: int) -> str:
        plat = C.PLATFORM[source]
        if plat == "JDE_E1":
            return "FIELD"
        if plat == "ORACLE_EBS":
            if cust_pos < -1:
                return C.S7_UNRESOLVED_SUBINV[-2 - cust_pos]
            return f"CSG{cust_pos + 1:05d}"
        return f"CSG-{self._kunnr[(source, cust_pos)]}"

    @staticmethod
    def _code(source: str, status: str, k: int) -> str:
        """Raw ERP code variant for a conformed status (stable per slice)."""
        if C.PLATFORM[source] == "JDE_E1":
            return {"AVAILABLE": "", "QUALITY_INSPECTION": "QI"[k % 2], "HOLD": "H", "BLOCKED": "RM"[k % 2]}[status]
        return ""

    # ------------------------------------------------------------------------------------------- initial state
    def _initial_state(self) -> pd.DataFrame:
        rng = self.rng
        start = self.day
        rows: list[dict] = []
        sps = self.m.stock_points
        u = rng.random((len(sps), 8))
        for r, uu in zip(sps.itertuples(), u):
            it = self._item_attr(r.source, r.item_pos)
            if r.holding == "I":
                n_lots = r.target_lots
                for k in range(n_lots):
                    qty = self._round(r.source, r.item_pos, r.lot_qty * float(rng.uniform(0.3, 1.0)))
                    if it.lot_controlled:
                        lot = self._new_lot(r.source, start - dt.timedelta(days=int(rng.integers(5, 400))))
                        exp = self._expiry(it, start, int(rng.integers(30, 600)))
                        if exp >= 0 and rng.random() < 0.05:      # some lots age toward expiry inside the window
                            exp = C.day_num(start) + int(rng.integers(-15, 110))
                    else:
                        lot, exp = "", -1
                    secondary = bool(uu[k % 8] < 0.3) if it.lot_controlled else (k == 1)
                    loc = self._loc_internal(r.source, r.org, it, r.sp, secondary)
                    status, release = "AVAILABLE", -1
                    v = float(rng.random())
                    if it.lot_controlled or C.PLATFORM[r.source] != "ORACLE_EBS":
                        if v < 0.05:
                            status, release = "QUALITY_INSPECTION", C.day_num(start) + int(rng.integers(1, 6))
                        elif v < 0.07:
                            status, release = "HOLD", C.day_num(start) + int(rng.integers(3, 15))
                        elif v < 0.09:
                            status, release = "BLOCKED", C.day_num(start) + int(rng.integers(3, 15))
                        elif C.PLATFORM[r.source] == "SAP_S4" and v < 0.10:
                            status, release = "RESTRICTED", C.day_num(start) + int(rng.integers(3, 15))
                        elif C.PLATFORM[r.source] == "SAP_S4" and v < 0.11:
                            status, release = "IN_TRANSIT", C.day_num(start) + int(rng.integers(1, 5))
                    if C.PLATFORM[r.source] == "SAP_S4" and status == "HOLD":
                        status = "RESTRICTED"            # SAP has no hold stock type
                    lotst = status if (C.PLATFORM[r.source] == "ORACLE_EBS" and it.lot_controlled
                                       and status != "AVAILABLE") else ""
                    rows.append(self._slice(r.sp, r.source, r.org, loc, r.item_pos, lot, exp, "I", -1, status,
                                            self._code(r.source, status, h(r.sp, k)), qty, release, lotst))
                plat = C.PLATFORM[r.source]
                if plat == "ORACLE_EBS" and not it.lot_controlled and uu[5] < 0.30:
                    sub, st = [("MRB", "BLOCKED"), ("RTN", "NON_NETTABLE_LOCATION"), ("INSP", "QUALITY_INSPECTION")][
                        int(uu[6] * 3) % 3]
                    qty = self._round(r.source, r.item_pos, r.lot_qty * 0.3 * float(rng.uniform(0.2, 1.0)))
                    rows.append(self._slice(r.sp, r.source, r.org, sub, r.item_pos, "", -1, "I", -1, st, "", qty))
                if plat == "SAP_S4" and uu[5] < 0.20:
                    st = "NON_NETTABLE_LOCATION" if uu[6] < 0.6 else "RETURNS"
                    qty = self._round(r.source, r.item_pos, r.lot_qty * 0.25 * float(rng.uniform(0.2, 1.0)))
                    lot = self._new_lot(r.source, start) if it.lot_controlled else ""
                    exp = self._expiry(it, start, int(rng.integers(60, 500))) if it.lot_controlled else -1
                    rows.append(self._slice(r.sp, r.source, r.org, "RT01", r.item_pos, lot, exp, "I", -1, st, "", qty))
            else:
                loc = self._consignment_loc(r.source, r.org, r.cust_pos)
                n_lots = max(1, r.target_lots)
                split = self._split_par(r.par, n_lots)
                s3 = (r.source == "ORA_AMER" and r.cust_pos >= 0 and uu[7] < 0.35)
                for k, q in enumerate(split):
                    lot = self._new_lot(r.source, start - dt.timedelta(days=int(rng.integers(10, 200))))
                    exp = self._expiry(it, start, int(rng.integers(30, 240)))
                    exp = max(exp, C.day_num(C.HISTORY_END) + 200)
                    if s3 and k == 0:
                        exp = C.day_num(C.S3_EXPIRY)          # S3: consigned sterile lots, last valid day 11-29
                    rows.append(self._slice(r.sp, r.source, r.org, loc, r.item_pos, lot, exp, "C", r.cust_pos,
                                            "AVAILABLE", "", q * 1000))
        df = pd.DataFrame(rows, columns=STATE_COLS)
        df = self._backflush(df, C.day_num(start))       # S6 holds from the first day
        return self._consolidate(df)

    @staticmethod
    def _split_par(par: int, n_lots: int) -> list[int]:
        n_lots = max(1, min(n_lots, par))
        base = par // n_lots
        out = [base] * n_lots
        out[0] += par - base * n_lots
        return out

    def _initial_orders(self) -> pd.DataFrame:
        rows = []
        for src in C.SOURCES:
            target = C.VOLUMES[src][2]
            for _ in range(target):
                rows.append(self._new_order(src, opened_back=int(self.rng.integers(0, 20))))
            for _ in range(int(target * 0.3)):     # recently closed orders still in the extract
                o = self._new_order(src, opened_back=int(self.rng.integers(10, 40)))
                o["done"] = o["qty"]
                o["closed"] = C.day_num(self.day) - int(self.rng.integers(0, 8))
                rows.append(o)
        df = pd.DataFrame(rows, columns=ORDER_COLS)
        for i in df.index[df["closed"] < 0]:
            frac = float(self.rng.uniform(0, 0.7))
            df.at[i, "done"] = self._round(df.at[i, "source"], df.at[i, "item_pos"], df.at[i, "qty"] * frac,
                                           minimum=False)
        return df

    def _new_order(self, src: str, opened_back: int = 0) -> dict:
        rng = self.rng
        plants = [o[0] for o in C.ORGS[src] if o[2] == "PLANT"]
        org = plants[int(rng.integers(0, len(plants)))]
        its = self._order_items[src]
        item_pos = int(its[int(rng.integers(0, len(its)))])
        it = self._item_attr(src, item_pos)
        hi = max(30.0, min(400.0, 220000.0 / float(it.cost_usd)))
        qty = int(round(float(rng.uniform(10, hi)))) * 1000
        self._order_seq[src] += 1
        opened = C.day_num(self.day) - opened_back
        released = opened + int(rng.integers(0, 3))
        return {"oid": h(src, self._order_seq[src]), "source": src, "org": org, "item_pos": item_pos,
                "order_no": self._order_seq[src], "qty": qty, "done": 0, "scrap": 0, "opened": opened,
                "released": released, "closed": -1, "on_hold": bool(rng.random() < 0.05), "deleted": False}

    def _initial_vendor(self) -> pd.DataFrame:
        """ORA_AMER vendor-owned consigned RM (MOQD is_consigned = 1): excluded from on-hand (T9, S11)."""
        si = self.m.src_items
        rm = si[(si["source"] == "ORA_AMER") & (si["category"] == "RM")].reset_index(drop=True)
        pick = np.sort(self.rng.choice(len(rm), size=18, replace=False))
        rows = []
        for k, p in enumerate(pick):
            it = rm.loc[p]
            lot = self._new_lot("ORA_AMER", self.day) if it["lot_controlled"] else ""
            qty = self._round("ORA_AMER", it["item_pos"], float(self.rng.uniform(50, 800)) * 1000)
            rows.append({"org": "OUS", "loc": "STORES", "item_pos": int(it["item_pos"]), "lot": lot, "qty": qty,
                         "vid": k + 1})
        return pd.DataFrame(rows)

    # ------------------------------------------------------------------------------------------- daily dynamics
    def advance(self) -> None:
        """Move the truth from ``self.day`` to the next day."""
        rng = self.rng
        self.day = self.day + dt.timedelta(days=1)
        d = C.day_num(self.day)
        S = self.state

        # 1. FX random walk ±0.3 %/day
        steps = rng.uniform(-C.FX_DAILY_STEP, C.FX_DAILY_STEP, len(C.CURRENCIES))
        for cur, s in zip(C.CURRENCIES, steps):
            if cur != "USD":
                self.fx[cur] = self.fx[cur] * (1.0 + float(s))

        # 2. pulled / scrapped expired stock leaves
        S = S[S["remove"] != d]

        # 3. releases (QI passed, holds lifted, transfers arrived, S2 quarantine lifted)
        rel = (S["release"] == d).to_numpy()
        if rel.any():
            S = S.copy()
            S.loc[rel, "status"] = "AVAILABLE"
            S.loc[rel, "code"] = ""
            S.loc[rel, "release"] = -1
            ora_lot = rel & (S["lotst"] != "").to_numpy()
            S.loc[ora_lot, "lotst"] = "AVAILABLE"          # Oracle lot status set back to Active
        S = S.copy()

        # 4. expiry: expired lots are pulled from customers within 1–7 days, scrapped internally within 3–20
        newly = ((S["expiry"] >= 0) & (S["expiry"] < d) & (S["remove"] < 0)).to_numpy()
        if newly.any():
            idx = np.flatnonzero(newly)
            cons = (S["holding"].to_numpy()[idx] == "C")
            delay = np.where(cons, rng.integers(1, C.S3_PULL_MAX_DAYS + 1, len(idx)), rng.integers(3, 21, len(idx)))
            S.iloc[idx, S.columns.get_loc("remove")] = d + delay

        # 5. story S2 — ORA_INTL hip stem lots quarantined 11-25, released 12-04
        if self.day == C.S2_QUARANTINE_START:
            stems = {r.item_pos for r in self.m.src_items.itertuples()
                     if r.source == "ORA_INTL" and r.family == "Hip stem"}
            m = ((S["source"] == "ORA_INTL") & S["item_pos"].isin(stems) & (S["lot"] != "")
                 & (S["status"] == "AVAILABLE")).to_numpy()
            S.loc[m, "status"] = "BLOCKED"
            S.loc[m, "lotst"] = "BLOCKED"
            S.loc[m, "release"] = C.day_num(C.S2_RELEASE)

        # 6. random status changes (~0.3 % of positions / day)
        S = self._status_changes(S, d)

        # 7. consumption: surgeries at customers, issues to production / shipments internally
        S = self._consume(S, d)

        # 8. replenishment (consignment top-ups, internal receipts incl. S12 RM receipts in QI)
        S = self._replenish(S, d)

        # 9. S6 — JDE_AMER backflush timing: 6–10 internal positions negative every day
        S = self._backflush(S, d)

        # 10. SAP RT01 never carries AVAILABLE (LABST in RT01 = non-nettable location)
        rt = ((S["source"] == "SAP_S4") & (S["loc"] == "RT01") & (S["status"] == "AVAILABLE")).to_numpy()
        if rt.any():
            S.loc[rt, "status"] = "NON_NETTABLE_LOCATION"

        self.state = self._consolidate(S)
        self._advance_orders(d)
        self._advance_vendor()

    def _status_changes(self, S: pd.DataFrame, d: int) -> pd.DataFrame:
        """~0.3 % of positions change status per day (holds, quarantines, re-inspection, SAP transfers)."""
        rng = self.rng
        elig = ((S["status"] == "AVAILABLE") & (S["kind"] == "S") & (S["loc"] != "RT01")
                & (S["release"] < 0) & ((S["expiry"] < 0) | (S["expiry"] >= d))).to_numpy()
        plat = S["source"].map(C.PLATFORM).to_numpy()
        oracle_nonlot = (plat == "ORACLE_EBS") & (S["lot"].to_numpy() == "")
        elig &= ~oracle_nonlot
        idx = np.flatnonzero(elig)
        if not len(idx):
            return S
        n = int(rng.binomial(len(idx), 0.003))
        if n == 0:
            return S
        pick = np.sort(rng.choice(idx, size=n, replace=False))
        new_status = np.array(["HOLD", "BLOCKED", "QUALITY_INSPECTION", "IN_TRANSIT"])[rng.integers(0, 4, n)]
        back = d + rng.integers(4, 21, n)
        frac = rng.uniform(0.1, 1.0, n)
        add = []
        c_src, c_qty, c_hold = S.columns.get_loc("source"), S.columns.get_loc("qty"), S.columns.get_loc("holding")
        for j, i in enumerate(pick):
            src = S.iat[i, c_src]
            p = C.PLATFORM[src]
            st = str(new_status[j])
            consigned = S.iat[i, c_hold] == "C"
            if p == "SAP_S4":
                # stock moved between stock types (MSKU: KUINS / KUEIN only): split part of the quantity off
                if consigned:
                    st = "QUALITY_INSPECTION" if st in ("BLOCKED", "QUALITY_INSPECTION") else "RESTRICTED"
                elif st == "HOLD":
                    st = "RESTRICTED"
                q = int(S.iat[i, c_qty])
                part = min(q, self._round(src, S.iat[i, S.columns.get_loc("item_pos")], q * float(frac[j])))
                row = S.iloc[i].to_dict()
                row.update(sid=self._next_sid, qty=part, status=st, release=int(back[j]), code="")
                self._next_sid += 1
                add.append(row)
                S.iat[i, c_qty] = q - part
            else:
                if st == "IN_TRANSIT":
                    st = "QUALITY_INSPECTION"
                S.iat[i, S.columns.get_loc("status")] = st
                S.iat[i, S.columns.get_loc("code")] = self._code(src, st, h(S.iat[i, 0], d))
                S.iat[i, S.columns.get_loc("release")] = int(back[j])
                if p == "ORACLE_EBS":
                    S.iat[i, S.columns.get_loc("lotst")] = st
        if add:
            S = pd.concat([S, pd.DataFrame(add, columns=STATE_COLS)], ignore_index=True)
        return S

    def _consume(self, S: pd.DataFrame, d: int) -> pd.DataFrame:
        rng = self.rng
        usable = ((S["status"] == "AVAILABLE") & (S["kind"] == "S") & ((S["expiry"] < 0) | (S["expiry"] >= d))
                  & (S["qty"] > 0)).to_numpy()
        # consignment: one implant per surgery from the earliest-expiring usable lot of the stock point
        cons_sp = self.sp[self.sp["holding"] == "C"]
        used = rng.random(len(cons_sp)) < cons_sp["usage_p"].to_numpy()
        two = rng.random(len(cons_sp)) < 0.15
        n_use = pd.Series(np.where(used, np.where(two, 2, 1), 0), index=cons_sp.index)
        n_use = n_use[n_use > 0]
        if len(n_use):
            cand = S[usable & (S["holding"] == "C").to_numpy() & S["sp"].isin(n_use.index).to_numpy()]
            if len(cand):
                cand = cand.assign(_e=np.where(cand["expiry"] < 0, 10 ** 9, cand["expiry"]))
                first = cand.sort_values(["sp", "_e", "sid"], kind="mergesort").groupby("sp", sort=True).head(1)
                take = np.minimum(first["qty"].to_numpy(), n_use.loc[first["sp"].to_numpy()].to_numpy() * 1000)
                S.loc[first.index, "qty"] = first["qty"].to_numpy() - take
        # internal issues
        internal = usable & (S["holding"] == "I").to_numpy() & (S["loc"] != "RT01").to_numpy()
        idx = np.flatnonzero(internal)
        fire = rng.random(len(idx)) < 0.45
        frac = rng.uniform(0.0, 0.07, len(idx))
        qty = S["qty"].to_numpy()
        steps = S["step"].to_numpy()[idx].astype(np.int64)
        issue = np.floor(qty[idx] * frac / steps).astype(np.int64) * steps
        issue = np.where(fire, np.minimum(issue, qty[idx]), 0)
        new_qty = qty.copy()
        new_qty[idx] = qty[idx] - issue
        S["qty"] = new_qty
        keep = (S["qty"] > 0).to_numpy() | (S["kind"] == "B").to_numpy()
        return S[keep]

    def _replenish(self, S: pd.DataFrame, d: int) -> pd.DataFrame:
        rng = self.rng
        sp = self.sp
        live = S[(S["kind"] == "S") & ((S["expiry"] < 0) | (S["expiry"] >= d)) & (S["sp"] >= 0)]
        tot = live.groupby("sp")["qty"].sum().reindex(sp.index, fill_value=0).to_numpy()
        lots = live[live["lot"] != ""].groupby("sp")["lot"].nunique().reindex(sp.index, fill_value=0).to_numpy()
        u = rng.random(len(sp))
        hold = sp["holding"].to_numpy()
        need_c = (hold == "C") & (tot <= 0.6 * sp["par"].to_numpy() * 1000)
        need_i = ((hold == "I") & (u <= 0.5)
                  & ((tot < 0.35 * sp["lot_qty"].to_numpy() * sp["target_lots"].to_numpy())
                     | (sp["lotc"].to_numpy() & (lots < sp["target_lots"].to_numpy()))))
        add: list[dict] = []
        today = self.day
        ids = sp.index.to_numpy()
        for j in np.flatnonzero(need_c | need_i):
            sp_id = int(ids[j])
            r = sp.loc[sp_id]
            it = self._item_attr(r["source"], r["item_pos"])
            if need_c[j]:
                q = int(r["par"]) * 1000 - int(tot[j])
                q = max(1000, (q // 1000) * 1000)
                lot = self._new_lot(r["source"], today)
                exp = max(self._expiry(it, today, int(rng.integers(20, 200))), d + 300)
                loc = self._consignment_loc(r["source"], r["org"], int(r["cust_pos"]))
                add.append(self._slice(sp_id, r["source"], r["org"], loc, r["item_pos"], lot, exp, "C",
                                       r["cust_pos"], "AVAILABLE", "", q))
            else:
                add.extend(self._receipt(sp_id, r, it, d))
        # S12 — JDE_APAC RM receipts land in quality inspection every day (at least two receipts)
        apac_rm = sp["is_rm_lot_apac"].to_numpy()
        n_apac = int((need_i & apac_rm).sum())
        if n_apac < 2:
            pool = ids[apac_rm & ~need_i]
            for sp_id in np.sort(rng.choice(pool, size=2 - n_apac, replace=False)):
                r = sp.loc[int(sp_id)]
                add.extend(self._receipt(int(sp_id), r, self._item_attr("JDE_APAC", r["item_pos"]), d))
        if add:
            S = pd.concat([S, pd.DataFrame(add, columns=STATE_COLS)], ignore_index=True)
        return S

    def _receipt(self, sp_id: int, r, it, d: int) -> list[dict]:
        rng = self.rng
        src, org = r["source"], r["org"]
        qty = self._round(src, r["item_pos"], r["lot_qty"] * float(rng.uniform(0.6, 1.0)))
        plat = C.PLATFORM[src]
        status, release, code = "AVAILABLE", -1, ""
        qi = (src == "JDE_APAC" and it.category == "RM" and it.lot_controlled) or float(rng.random()) < 0.35
        if qi and (it.lot_controlled or plat != "ORACLE_EBS"):
            status = "QUALITY_INSPECTION"
            lo, hi = (2, 7) if src == "JDE_APAC" else (2, 7)
            release = d + int(rng.integers(lo, hi))
            code = "Q" if plat == "JDE_E1" else ""
        if it.lot_controlled:
            lot = self._new_lot(src, self.day)
            exp = self._expiry(it, self.day, 0)
            loc = self._loc_internal(src, org, it, sp_id, float(rng.random()) < 0.3)
            lotst = status if (plat == "ORACLE_EBS" and status != "AVAILABLE") else ""
            return [self._slice(sp_id, src, org, loc, r["item_pos"], lot, exp, "I", -1, status, code, qty, release,
                                lotst)]
        loc = self._loc_internal(src, org, it, sp_id, False)
        return [self._slice(sp_id, src, org, loc, r["item_pos"], "", -1, "I", -1, status, code, qty, release)]

    def _backflush(self, S: pd.DataFrame, d: int) -> pd.DataFrame:
        rng = self.rng
        S = S[S["kind"] != "B"]
        k = int(rng.integers(C.S6_NEG_RANGE[0], C.S6_NEG_RANGE[1] + 1))
        pick = np.sort(rng.choice(self._bf_items, size=k, replace=False))
        neg = rng.integers(1, 41, k)
        rows = [self._slice(-1, "JDE_AMER", "M20", "BF01", int(p), "", -1, "I", -1, "AVAILABLE", "", -int(q) * 1000,
                            kind="B") for p, q in zip(pick, neg)]
        return pd.concat([S, pd.DataFrame(rows, columns=STATE_COLS)], ignore_index=True)

    def _advance_orders(self, d: int) -> None:
        rng = self.rng
        O = self.orders
        O = O[(O["closed"] < 0) | (O["closed"] >= d - 10)].copy()
        openm = (O["closed"] < 0).to_numpy() & (O["released"] <= d).to_numpy()
        idx = np.flatnonzero(openm)
        fire = rng.random(len(idx)) < 0.7
        frac = rng.uniform(0.0, 0.16, len(idx))
        scrap = rng.random(len(idx)) < 0.03
        qty = O["qty"].to_numpy()
        done = O["done"].to_numpy().copy()
        scr = O["scrap"].to_numpy().copy()
        prog = (np.floor(qty[idx] * frac / 1000) * 1000).astype(np.int64)
        done[idx] = done[idx] + np.where(fire, prog, 0)
        scr[idx] = scr[idx] + np.where(scrap, 1000, 0)
        O["done"] = done
        O["scrap"] = scr
        closed = O["closed"].to_numpy().copy()
        fin = (closed < 0) & (O["done"].to_numpy() + O["scrap"].to_numpy() >= qty)
        closed[fin] = d
        O["closed"] = closed
        dele = fin & (rng.random(len(O)) < 0.1)
        O.loc[dele, "deleted"] = True
        new = []
        for src in C.SOURCES:
            n_open = int(((O["source"] == src) & (O["closed"] < 0)).sum())
            target = int(round(C.VOLUMES[src][2] * float(rng.uniform(0.92, 1.08))))
            for _ in range(max(0, target - n_open)):
                new.append(self._new_order(src))
        if new:
            O = pd.concat([O, pd.DataFrame(new, columns=ORDER_COLS)], ignore_index=True)
        self.orders = O.reset_index(drop=True)

    def _advance_vendor(self) -> None:
        V = self.vendor.copy()
        f = self.rng.uniform(0.97, 1.03, len(V))
        V["qty"] = [self._round("ORA_AMER", p, q * ff) for p, q, ff in zip(V["item_pos"], V["qty"], f)]
        self.vendor = V

    @staticmethod
    def _consolidate(S: pd.DataFrame) -> pd.DataFrame:
        S = S.reset_index(drop=True)
        jde_nonlot = (S["source"].map(C.PLATFORM).to_numpy() == "JDE_E1") & (S["lot"].to_numpy() == "") \
            & (S["kind"].to_numpy() == "S")
        if jde_nonlot.any():
            sub = S[jde_nonlot]
            g = ["source", "org", "loc", "item_pos"]
            n_st = sub.groupby(g)["status"].transform("nunique")
            if (n_st > 1).any():
                # stock put into a location takes the location's lot status (that of its oldest slice)
                first = sub.sort_values("sid", kind="mergesort").groupby(g)[["status", "code", "release"]].transform("first")
                fix = sub.index[(n_st > 1).to_numpy()]
                S.loc[fix, "status"] = first.loc[fix, "status"]
                S.loc[fix, "code"] = first.loc[fix, "code"]
                S.loc[fix, "release"] = first.loc[fix, "release"]
        dup = S.duplicated(KEY, keep=False)
        if dup.any():
            one = S[~dup]
            many = S[dup]
            agg = many.sort_values("sid", kind="mergesort").groupby(KEY, sort=True, dropna=False).agg(
                sid=("sid", "min"), sp=("sp", "first"), expiry=("expiry", "first"), code=("code", "first"),
                lotst=("lotst", "first"), release=("release", "max"), remove=("remove", "max"),
                qty=("qty", "sum"), step=("step", "first"), created=("created", "min")).reset_index()
            S = pd.concat([one, agg[STATE_COLS]], ignore_index=True)
        S = S[(S["qty"] != 0)]
        return S.sort_values("sid", kind="mergesort").reset_index(drop=True)

    # ------------------------------------------------------------------------------------------- public
    def snapshot(self) -> DayState:
        fx_e8 = {c: (100000000 if c == "USD" else int(round(self.fx[c] * 1e8))) for c in C.CURRENCIES}
        return DayState(day=self.day, slices=self.state.copy(), orders=self.orders.copy(), vendor=self.vendor.copy(),
                        fx_e8=fx_e8)

    def run(self, until: dt.date):
        """Yield the state of every day from SIM_START to ``until`` (inclusive)."""
        if until < C.SIM_START:
            return
        yield self.snapshot()
        while self.day < until:
            self.advance()
            yield self.snapshot()


def extract_exists(source: str, day: dt.date) -> bool:
    return (source, day) not in C.MISSING_EXTRACTS

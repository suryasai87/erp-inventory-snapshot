"""Setup task: acceptance gate — the live gold fact against the oracle (computed from the generator's truth).

    python src/setup/verify.py --catalog <catalog> --start 2026-09-11 --end 2026-12-09 \
        [--profile DEFAULT --warehouse-id <id>]

1. Every date in the window: per date × source × category × holding the sums of on_hand_qty, nettable_qty,
   non_nettable_qty, every status column, expiring_30d_qty, the three USD values, row / lot / position counts —
   oracle (``src/synth/oracle.py``, straight from truth with the rules read from UC ref_nettable_rule) vs live.
2. Exact row-level comparison (every fact column but run_id / _loaded_at) for three full dates:
   2026-11-21 (S1 carried forward), 2026-11-30 (S3 expiry wave) and 2026-12-09 (history end) — when in the window.
3. Every planted story S1–S12 (contracts/synthetic_spec.md) and the DQ gates: reconciliation diff = 0,
   duplicate_grain 0, status_sum 0, unmapped 0 on every source-day; DQ counts equal the oracle's truth.
Prints the tables; raises (task FAILED) on any miss.
"""
from __future__ import annotations

import os
import sys


def _root() -> str:
    for i, a in enumerate(sys.argv):
        if a == "--root" and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith("--root="):
            return a.split("=", 1)[1]
    try:
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    except NameError:  # pragma: no cover
        return os.getcwd()


if _root() not in sys.path:
    sys.path.insert(0, _root())

import datetime as dt  # noqa: E402
from collections import defaultdict  # noqa: E402
from decimal import Decimal  # noqa: E402

from src.setup import common as cm  # noqa: E402
from src.pipeline import ddl  # noqa: E402
from src.pipeline.engine import make_engine  # noqa: E402
from src.synth import constants as C  # noqa: E402
from src.synth.oracle import QTY_COLS, VALUE_COLS, Oracle, RuleSet  # noqa: E402

EXACT_DATES = (dt.date(2026, 11, 21), dt.date(2026, 11, 30), dt.date(2026, 12, 9))
GROUP = ["snapshot_date", "source_system", "inventory_category", "holding_type"]
ROW_ATTRS = ["holding_type", "global_customer_id", "global_item_id", "uom", "lot_count", "position_count",
             "rule_version", "effective_extract_date", "is_carried_forward"]


def q4(v) -> int:
    """DECIMAL(18,4) → integer units of 1e-4 (exact)."""
    return int((Decimal(str(v)) * 10000).to_integral_value())


def c2(v) -> int:
    return int((Decimal(str(v)) * 100).to_integral_value())


class Gate:
    def __init__(self):
        self.rows: list[list] = []
        self.fails: list[str] = []

    def check(self, name: str, ok: bool, detail: str) -> bool:
        self.rows.append([name, "PASS" if ok else "FAIL", detail])
        if not ok:
            self.fails.append(f"{name}: {detail}")
        return ok


def load_rules(eng, fq_rules: str) -> RuleSet:
    rows = eng.execute(f"SELECT rule_version, source_system, holding_type, stock_status, is_nettable, effective_from "
                       f"FROM {fq_rules}")
    rules: dict[int, dict] = defaultdict(dict)
    eff: dict[int, dt.date] = {}
    for r in rows:
        v = int(r["rule_version"])
        rules[v][(r["source_system"], r["holding_type"], r["stock_status"])] = bool(r["is_nettable"])
        eff[v] = r["effective_from"] if isinstance(r["effective_from"], dt.date) else dt.date.fromisoformat(str(r["effective_from"]))
    if not rules:
        raise RuntimeError(f"{fq_rules} is empty — run init_reference first")
    return RuleSet(dict(rules), eff)


def live_groups(eng, fq_fact: str, start: dt.date, end: dt.date) -> dict[tuple, dict]:
    sums = ", ".join(f"sum({c}) AS {c}" for c in QTY_COLS + VALUE_COLS)
    rows = eng.execute(
        f"SELECT snapshot_date, source_system, inventory_category, holding_type, count(*) AS rows, "
        f"sum(lot_count) AS lot_count, sum(position_count) AS position_count, {sums} "
        f"FROM {fq_fact} WHERE snapshot_date BETWEEN :start AND :end GROUP BY ALL", {"start": start, "end": end})
    out = {}
    for r in rows:
        d = r["snapshot_date"] if isinstance(r["snapshot_date"], dt.date) else dt.date.fromisoformat(str(r["snapshot_date"]))
        k = (d, r["source_system"], r["inventory_category"], r["holding_type"])
        rec = {c: q4(r[c]) for c in QTY_COLS}
        rec.update({c: c2(r[c]) for c in VALUE_COLS})
        rec.update(rows=int(r["rows"]), lot_count=int(r["lot_count"]), position_count=int(r["position_count"]))
        out[k] = rec
    return out


def oracle_groups(fact) -> dict[tuple, dict]:
    g = fact.groupby(["snapshot_date", "source_system", "inventory_category", "holding_type"], sort=True)
    agg = g.agg(rows=("on_hand_qty", "size"), lot_count=("lot_count", "sum"), position_count=("position_count", "sum"),
                **{c: (c, "sum") for c in QTY_COLS + VALUE_COLS}).reset_index()
    out = {}
    for r in agg.to_dict(orient="records"):
        k = (r["snapshot_date"], r["source_system"], r["inventory_category"], r["holding_type"])
        rec = {c: int(r[c]) * 10 for c in QTY_COLS}                     # milli → 1e-4
        rec.update({c: int(r[c]) for c in VALUE_COLS})                  # cents
        rec.update(rows=int(r["rows"]), lot_count=int(r["lot_count"]), position_count=int(r["position_count"]))
        out[k] = rec
    return out


def live_rows(eng, fq_fact: str, day: dt.date) -> dict[tuple, dict]:
    cols = ["customer_key", "item_key", "inventory_category", "source_system"] + ROW_ATTRS + QTY_COLS + VALUE_COLS
    rows = eng.execute(f"SELECT {', '.join(cols)} FROM {fq_fact} WHERE snapshot_date = :d", {"d": day})
    out = {}
    for r in rows:
        k = (r["source_system"], r["customer_key"], r["item_key"], r["inventory_category"])
        rec = {c: q4(r[c]) for c in QTY_COLS}
        rec.update({c: c2(r[c]) for c in VALUE_COLS})
        ed = r["effective_extract_date"]
        rec.update(holding_type=r["holding_type"], global_customer_id=r["global_customer_id"],
                   global_item_id=r["global_item_id"], uom=r["uom"], lot_count=int(r["lot_count"]),
                   position_count=int(r["position_count"]), rule_version=int(r["rule_version"]),
                   effective_extract_date=ed if isinstance(ed, dt.date) else dt.date.fromisoformat(str(ed)),
                   is_carried_forward=bool(r["is_carried_forward"]))
        out[k] = rec
    return out


def oracle_rows(fact) -> dict[tuple, dict]:
    out = {}
    for r in fact.to_dict(orient="records"):
        k = (r["source_system"], r["customer_key"], r["item_key"], r["inventory_category"])
        rec = {c: int(r[c]) * 10 for c in QTY_COLS}
        rec.update({c: int(r[c]) for c in VALUE_COLS})
        rec.update(holding_type=r["holding_type"], global_customer_id=r["global_customer_id"],
                   global_item_id=r["global_item_id"], uom=r["uom"], lot_count=int(r["lot_count"]),
                   position_count=int(r["position_count"]), rule_version=int(r["rule_version"]),
                   effective_extract_date=r["effective_extract_date"], is_carried_forward=bool(r["is_carried_forward"]))
        out[k] = rec
    return out


def diff(a: dict, b: dict) -> list[str]:
    return [f"{k}: oracle {a.get(k)} live {b.get(k)}" for k in a if a.get(k) != b.get(k)]


def fmt_q(units: int) -> str:
    return f"{Decimal(units) / 10000:,.1f}"


def fmt_usd(cents: int) -> str:
    return f"{Decimal(cents) / 100:,.2f}"


def main(argv: list[str] | None = None) -> None:
    ap = cm.parser(__doc__.splitlines()[0])
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    args = cm.parse(ap, argv)
    start, end = cm.parse_date(args.start), cm.parse_date(args.end)
    eng = make_engine(args.profile, args.warehouse_id)
    sch = cm.schemas(args)
    cat = args.catalog
    g = lambda t: ddl.fq(cat, sch["gold"], t)  # noqa: E731
    b = lambda t: ddl.fq(cat, sch["bronze"], t)  # noqa: E731
    gate = Gate()
    rules = load_rules(eng, g("ref_nettable_rule"))
    cm.log("verify", f"window {start}..{end} engine={eng.name} rule versions {sorted(rules.rules)}")

    # ------------------------------------------------------------------ 1 + 2: oracle vs live
    live = live_groups(eng, g("fact_inventory_snapshot_daily"), start, end)
    exact = [d for d in EXACT_DATES if start <= d <= end]
    orc_all: dict[tuple, dict] = {}
    info_by_day: dict[dt.date, dict] = {}
    orc_fact_by_day = {}
    for day, fact, info in Oracle().run(start, end, rules):
        orc_all.update(oracle_groups(fact))
        info_by_day[day] = info
        if day in exact or day == end:
            orc_fact_by_day[day] = fact
    group_bad = []
    for k in sorted(set(orc_all) | set(live)):
        o, lv = orc_all.get(k), live.get(k)
        if o is None or lv is None:
            group_bad.append(f"{k}: {'missing in live' if lv is None else 'not expected by oracle'}")
            continue
        d = diff(o, lv)
        if d:
            group_bad.append(f"{k}: " + "; ".join(d[:4]))
    n_days = (end - start).days + 1
    gate.check("oracle = live, every date x source x category x holding",
               not group_bad, f"{len(orc_all)} groups over {n_days} dates, {len(group_bad)} mismatching"
               + (f" e.g. {group_bad[0]}" if group_bad else ""))

    per_src = []
    for src in C.SOURCES:
        o = {c: sum(v[c] for k, v in orc_all.items() if k[0] == end and k[1] == src) for c in
             ("on_hand_qty", "nettable_qty", "on_hand_value_usd", "nettable_value_usd", "rows")}
        lv = {c: sum(v[c] for k, v in live.items() if k[0] == end and k[1] == src) for c in o}
        per_src.append([src, fmt_q(o["on_hand_qty"]), fmt_q(lv["on_hand_qty"]), fmt_q(o["nettable_qty"]),
                        fmt_q(lv["nettable_qty"]), fmt_usd(o["on_hand_value_usd"]), fmt_usd(lv["on_hand_value_usd"]),
                        o["rows"], lv["rows"], "OK" if o == lv else "MISMATCH"])
    cm.print_table(["source", "on-hand oracle", "on-hand live", "nettable oracle", "nettable live",
                    "value USD oracle", "value USD live", "rows oracle", "rows live", "match"], per_src,
                   title=f"per-source totals on {end} (oracle from truth vs live gold fact)")

    for day in exact:
        o_rows = oracle_rows(orc_fact_by_day[day])
        l_rows = live_rows(eng, g("fact_inventory_snapshot_daily"), day)
        bad = [f"{k}: missing in live" for k in o_rows if k not in l_rows]
        bad += [f"{k}: unexpected row" for k in l_rows if k not in o_rows]
        for k in o_rows:
            if k in l_rows:
                d = diff(o_rows[k], l_rows[k])
                if d:
                    bad.append(f"{k}: " + "; ".join(d[:3]))
        gate.check(f"exact row-level match {day}", not bad,
                   f"{len(o_rows)} oracle rows vs {len(l_rows)} live rows, {len(bad)} differences"
                   + (f" e.g. {bad[0]}" if bad else ""))

    # ------------------------------------------------------------------ 3: DQ gates
    p = {"start": start, "end": end}
    dq = eng.execute(f"SELECT snapshot_date, source_system, check_name, status, observed_value, expected_value "
                     f"FROM {g('dq_check_result')} WHERE snapshot_date BETWEEN :start AND :end", p)
    dqd = {(r["snapshot_date"] if isinstance(r["snapshot_date"], dt.date) else dt.date.fromisoformat(str(r["snapshot_date"])),
            r["source_system"], r["check_name"]): r for r in dq}
    gate.check("dq_check_result complete", len(dqd) == n_days * len(C.SOURCES) * 9,
               f"{len(dqd)} rows for {n_days} dates x 6 sources x 9 checks")
    for chk in ("bronze_fact_reconciliation", "wip_reconciliation", "duplicate_grain", "status_sum", "unmapped_category"):
        bad = [k for k, r in dqd.items() if k[2] == chk and r["status"] != "PASS"]
        if chk.endswith("reconciliation"):
            bad += [k for k, r in dqd.items() if k[2] == chk and Decimal(str(r["observed_value"])) != Decimal(str(r["expected_value"]))]
        gate.check(f"DQ {chk} = 0 on every source-day", not bad, f"{len(bad)} source-days off" + (f" e.g. {bad[0]}" if bad else ""))
    neg_bad, unres_bad, vend_bad = [], [], []
    for day, info in info_by_day.items():
        for src in C.SOURCES:
            if src in info["missing"]:
                continue
            r = dqd.get((day, src, "negative_on_hand"))
            if r is None or int(Decimal(str(r["observed_value"]))) != info["negative"][src]:
                neg_bad.append((day, src))
            r = dqd.get((day, src, "unresolved_customer"))
            if r is None or int(Decimal(str(r["observed_value"]))) != info["unresolved"][src][0]:
                unres_bad.append((day, src))
            r = dqd.get((day, src, "vendor_owned_excluded"))
            if r is None or q4(r["observed_value"]) != info["vendor_qty"][src] * 10:
                vend_bad.append((day, src))
    gate.check("DQ negative_on_hand counts = truth", not neg_bad, f"{len(neg_bad)} source-days off")
    gate.check("DQ unresolved_customer counts = truth", not unres_bad, f"{len(unres_bad)} source-days off")
    gate.check("DQ vendor_owned_excluded qty = truth", not vend_bad, f"{len(vend_bad)} source-days off")

    # ------------------------------------------------------------------ stories S1–S12
    stories(eng, gate, g, b, start, end, live, orc_all, dqd, info_by_day)

    cm.print_table(["check", "result", "detail"], gate.rows, title="acceptance gate")
    if gate.fails:
        raise RuntimeError(f"{len(gate.fails)} acceptance check(s) failed:\n  " + "\n  ".join(gate.fails))
    cm.log("ok", f"all {len(gate.rows)} acceptance checks pass for {start}..{end}")


def _sum(groups: dict, day: dt.date, src: str, col: str, cat: str | None = None, holding: str | None = None) -> int:
    return sum(v[col] for k, v in groups.items() if k[0] == day and k[1] == src and (cat is None or k[2] == cat)
               and (holding is None or k[3] == holding))


def _days(a: dt.date, b: dt.date) -> list[dt.date]:
    return [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]


def stories(eng, gate: Gate, g, b, start, end, live, orc, dqd, info_by_day) -> None:
    fact = g("fact_inventory_snapshot_daily")
    inwin = lambda *ds: all(start <= d <= end for d in ds)  # noqa: E731

    # S1 missing extract — JDE_AMER 2026-11-21 carried forward from 11-20
    d1, d0 = C.S1_MISSING[1], C.S1_MISSING[1] - dt.timedelta(days=1)
    if inwin(d0, d1):
        a = eng.execute(f"SELECT status, effective_extract_date FROM {g('snapshot_load_audit')} "
                        "WHERE snapshot_date = :d AND source_system = 'JDE_AMER'", {"d": d1})
        cf = eng.execute(f"SELECT count(*) AS n, count_if(is_carried_forward) AS cf FROM {fact} "
                         "WHERE snapshot_date = :d AND source_system = 'JDE_AMER'", {"d": d1})[0]
        same = eng.execute(
            f"SELECT count(*) AS n FROM (SELECT customer_key, item_key, inventory_category, on_hand_qty FROM {fact} "
            "WHERE snapshot_date = :d1 AND source_system = 'JDE_AMER') x FULL OUTER JOIN "
            f"(SELECT customer_key, item_key, inventory_category, on_hand_qty FROM {fact} "
            "WHERE snapshot_date = :d0 AND source_system = 'JDE_AMER') y USING (customer_key, item_key, inventory_category) "
            "WHERE x.on_hand_qty IS NULL OR y.on_hand_qty IS NULL OR x.on_hand_qty <> y.on_hand_qty", {"d1": d1, "d0": d0})[0]
        ok = (len(a) == 1 and a[0]["status"] == "CARRIED_FORWARD" and str(a[0]["effective_extract_date"]) == str(d0)
              and int(cf["n"]) > 0 and int(cf["n"]) == int(cf["cf"]) and int(same["n"]) == 0)
        gate.check("S1 missing extract JDE_AMER 2026-11-21", ok,
                   f"audit {a[0]['status'] if a else None} eff {a[0]['effective_extract_date'] if a else None}; "
                   f"{cf['cf']}/{cf['n']} rows carried forward; {same['n']} rows differ in qty from {d0}")

    # S2 quarantine — ORA_INTL hip stems blocked 11-25 … 12-03, released 12-04
    qs, rel = C.S2_QUARANTINE_START, C.S2_RELEASE
    if inwin(qs - dt.timedelta(days=1), rel):
        base = _sum(live, qs - dt.timedelta(days=1), "ORA_INTL", "blocked_qty", "FG")
        during = [_sum(live, d, "ORA_INTL", "blocked_qty", "FG") for d in _days(qs, rel - dt.timedelta(days=1))]
        after = _sum(live, rel, "ORA_INTL", "blocked_qty", "FG")
        ok = all(x > 0 and x > 2 * base for x in during) and after < 0.5 * during[-1]
        gate.check("S2 ORA_INTL hip-stem quarantine 11-25..12-03", ok,
                   f"FG blocked 11-24 {fmt_q(base)}; 11-25..12-03 min {fmt_q(min(during))} max {fmt_q(max(during))}; "
                   f"12-04 {fmt_q(after)}")

    # S3 expiry wave — ORA_AMER consigned lots, last valid day 11-29
    ex = C.S3_EXPIRY + dt.timedelta(days=1)
    pull_by = ex + dt.timedelta(days=C.S3_PULL_MAX_DAYS)
    if inwin(dt.date(2026, 9, 20), dt.date(2026, 11, 7), ex, pull_by):
        early = [_sum(live, d, "ORA_AMER", "expiring_30d_qty", holding="CUSTOMER_CONSIGNMENT")
                 for d in _days(dt.date(2026, 11, 1), dt.date(2026, 11, 7))]
        baseline = [_sum(live, d, "ORA_AMER", "expiring_30d_qty", holding="CUSTOMER_CONSIGNMENT")
                    for d in _days(max(start, dt.date(2026, 9, 11)), dt.date(2026, 9, 20))]
        exp_ser = {d: _sum(live, d, "ORA_AMER", "expired_qty", holding="CUSTOMER_CONSIGNMENT")
                   for d in _days(start, end)}
        pre = [v for d, v in exp_ser.items() if d < ex]
        cleared = next((d for d in _days(ex, end) if exp_ser[d] == 0), None)
        ok = (sum(early) / len(early) >= 3 * max(1, sum(baseline) / len(baseline)) and exp_ser[ex] > 0
              and all(v == 0 for v in pre) and cleared is not None and cleared <= pull_by)
        gate.check("S3 ORA_AMER consigned expiry wave 11-30", ok,
                   f"expiring_30d early Nov avg {fmt_q(sum(early) // len(early))} vs mid-Sep avg "
                   f"{fmt_q(sum(baseline) // len(baseline))}; expired at customers on {ex} {fmt_q(exp_ser[ex])}, "
                   f"back to 0 on {cleared} (limit {pull_by}); before {ex}: {fmt_q(max(pre) if pre else 0)}")

    # S4 SAP double count / S5 JDE decimals — on the window's last date
    d = end
    sap_fact = _sum(live, d, "SAP_S4", "on_hand_qty") - _sum(live, d, "SAP_S4", "wip_in_process_qty")
    naive = eng.execute(
        f"SELECT (SELECT sum(LABST + INSME + SPEME + UMLME + EINME + RETME) FROM {b('sap_mard')} WHERE _extract_date = :d) "
        f"+ (SELECT sum(CLABS + CINSM + CSPEM + CUMLM + CEINM + CRETM) FROM {b('sap_mchb')} WHERE _extract_date = :d) "
        f"+ (SELECT sum(KULAB + KUINS + KUEIN) FROM {b('sap_msku')} WHERE _extract_date = :d) AS naive", {"d": d})[0]["naive"]
    sap_or = _sum(orc, d, "SAP_S4", "on_hand_qty")
    gate.check("S4 SAP batch rule (MARD + MCHB not double counted)",
               _sum(live, d, "SAP_S4", "on_hand_qty") == sap_or and q4(naive) > sap_fact,
               f"fact stock on-hand {fmt_q(sap_fact)} = oracle; naive MARD+MCHB+MSKU {fmt_q(q4(naive))} "
               f"(x{q4(naive) / max(1, sap_fact):.2f})")
    w91 = _sum(live, d, "JDE_EMEA", "on_hand_qty") - _sum(live, d, "JDE_EMEA", "wip_in_process_qty")
    raw = eng.execute(f"SELECT sum(LIPQOH) AS s FROM {b('jde_f41021')} WHERE _extract_date = :d AND _source_system = 'JDE_EMEA'",
                      {"d": d})[0]["s"]
    gate.check("S5 JDE_EMEA implied decimals",
               _sum(live, d, "JDE_EMEA", "on_hand_qty") == _sum(orc, d, "JDE_EMEA", "on_hand_qty")
               and int(raw) * 10000 == 100 * w91,
               f"fact stock on-hand {fmt_q(w91)} = oracle; naive undivided sum {int(raw):,} = 100x")

    # S6 negative on hand — JDE_AMER 6–10 positions daily
    neg = {dd: int(Decimal(str(r["observed_value"]))) for (dd, s, c), r in dqd.items()
           if s == "JDE_AMER" and c == "negative_on_hand"}
    st = {dd: r["status"] for (dd, s, c), r in dqd.items() if s == "JDE_AMER" and c == "negative_on_hand"}
    ok = bool(neg) and all(C.S6_NEG_RANGE[0] <= v <= C.S6_NEG_RANGE[1] and st[dd] == "WARN" for dd, v in neg.items())
    gate.check("S6 JDE_AMER negative on hand (DQ WARN, 6-10 daily)", ok,
               f"{len(neg)} days, count range {min(neg.values()) if neg else None}..{max(neg.values()) if neg else None}")

    # S7 unresolved customer — ORA_AMER
    un = eng.execute(f"SELECT count(*) AS n, sum(on_hand_qty) AS q FROM {fact} WHERE snapshot_date = :d "
                     "AND customer_key = 'ORA_AMER|UNRESOLVED'", {"d": end})[0]
    w = dqd.get((end, "ORA_AMER", "unresolved_customer"))
    gate.check("S7 ORA_AMER unresolved consignment", int(un["n"]) > 0 and w is not None and w["status"] == "WARN",
               f"{un['n']} fact rows on ORA_AMER|UNRESOLVED (qty {un['q']}); DQ {w['status'] if w else None}")

    # S8 cross-ERP customer GC-00001
    s8 = eng.execute(f"SELECT c.customer_key, c.source_system, (SELECT count(*) FROM {fact} f WHERE f.snapshot_date = :d "
                     "AND f.customer_key = c.customer_key) AS n FROM " + g("dim_customer") +
                     " c WHERE c.global_customer_id = 'GC-00001' ORDER BY c.source_system", {"d": end})
    gate.check("S8 Northlake Health System GC-00001 in 3 ERPs",
               sorted(r["source_system"] for r in s8) == sorted(C.S8_SOURCES) and all(int(r["n"]) > 0 for r in s8),
               ", ".join(f"{r['customer_key']} ({r['n']} rows)" for r in s8))

    # S9 custom material type ZIMP → FG
    z = eng.execute(f"SELECT count(*) AS items, count_if(inventory_category = 'FG') AS fg FROM {g('dim_item')} "
                    "WHERE source_system = 'SAP_S4' AND source_category_value = 'ZIMP'")[0]
    zf = eng.execute(f"SELECT count(*) AS n, count_if(f.inventory_category = 'FG') AS ok FROM {fact} f "
                     f"JOIN {g('dim_item')} i ON i.item_key = f.item_key WHERE f.snapshot_date = :d "
                     "AND i.source_category_value = 'ZIMP' AND f.wip_in_process_qty = 0", {"d": end})[0]
    unm = [k for k, r in dqd.items() if k[2] == "unmapped_category" and r["status"] != "PASS"]
    gate.check("S9 SAP ZIMP mapped to FG, 0 unmapped",
               int(z["items"]) > 0 and z["items"] == z["fg"] and int(zf["n"]) > 0 and zf["n"] == zf["ok"] and not unm,
               f"{z['fg']}/{z['items']} ZIMP items FG; {zf['n']} ZIMP stock rows on {end}; unmapped source-days {len(unm)}")

    # S10 non-nettable storage location RT01
    nn = [(dd, _sum(live, dd, "SAP_S4", "non_nettable_location_qty", holding="INTERNAL")) for dd in _days(start, end)]
    gate.check("S10 SAP RT01 non-nettable location > 0", all(v > 0 for _, v in nn),
               f"SAP_S4 internal non_nettable_location_qty min {fmt_q(min(v for _, v in nn))} over {len(nn)} days")

    # S11 vendor-owned excluded
    vo = [int(q4(r["observed_value"])) for (dd, s, c), r in dqd.items() if s == "ORA_AMER" and c == "vendor_owned_excluded"]
    gate.check("S11 ORA_AMER vendor-owned excluded (DQ INFO > 0)", bool(vo) and all(v > 0 for v in vo),
               f"{len(vo)} days, excluded qty min {fmt_q(min(vo)) if vo else None}")

    # S12 QI inbound — JDE_APAC RM quality inspection every day
    qi = [(dd, _sum(live, dd, "JDE_APAC", "quality_inspection_qty", "RM")) for dd in _days(start, end)]
    gate.check("S12 JDE_APAC RM in quality inspection every day", all(v > 0 for _, v in qi),
               f"min {fmt_q(min(v for _, v in qi))} over {len(qi)} days")

    # calibration: every source × category has rows every day
    missing = [(dd, s, c) for dd in _days(start, end) for s in C.SOURCES for c in C.CATEGORIES
               if not any(k[0] == dd and k[1] == s and k[2] == c for k in live)]
    gate.check("every source x category has rows every day", not missing,
               f"{len(missing)} gaps" + (f" e.g. {missing[0]}" if missing else ""))
    del info_by_day


if __name__ == "__main__":
    main()

"""Setup task: the governed metric view erp_inv_gold.mv_inventory_snapshot (UC metric view, YAML 1.1) + proof.

    python src/setup/metric_view.py --catalog <catalog> --warehouse-id <id> [--profile DEFAULT] \
        [--proof-date 2026-12-09]

Source: the fact, joined many-to-one to dim_item, dim_customer and dim_erp_source.
Measures: On Hand Qty, Nettable Qty, Non-Nettable Qty, Nettable % (value-weighted: Nettable Value / On Hand Value,
divide last), On Hand Value USD, Nettable Value USD, Non-Nettable Value USD, Expiring 30d Qty.
Dimensions: Snapshot Date, ERP, ERP Name, Category, Holding Type, Customer, Global Customer, Item, Franchise.
Inventory is semi-additive over time: every additive measure is a window measure ordered by Snapshot Date with
``range: current`` and ``semiadditive: last`` — grouped by date it is that day's stock; without the date it is the
LAST snapshot date inside the filter (period-end), never a sum across days.
Proof (fails the task on any difference): for --proof-date every measure from the view equals the same aggregate on
the fact, in total and per ERP × category; and the ungrouped view equals the fact's latest snapshot date.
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

from decimal import Decimal  # noqa: E402

from src.setup import common as cm  # noqa: E402
from src.pipeline import ddl  # noqa: E402
from src.pipeline.engine import WarehouseEngine  # noqa: E402

VIEW = "mv_inventory_snapshot"
# (measure name, fact column it sums, synonyms, format)
ADDITIVE = [
    ("On Hand Qty", "on_hand_qty", ["on hand", "inventory on hand", "stock quantity"], "number"),
    ("Nettable Qty", "nettable_qty", ["nettable inventory", "MRP-nettable quantity", "usable supply"], "number"),
    ("Non-Nettable Qty", "non_nettable_qty", ["non nettable inventory", "blocked or held stock", "unusable quantity"],
     "number"),
    ("On Hand Value USD", "on_hand_value_usd", ["inventory value", "stock value", "on hand value"], "usd"),
    ("Nettable Value USD", "nettable_value_usd", ["nettable value", "usable inventory value", "supply value"], "usd"),
    ("Non-Nettable Value USD", "non_nettable_value_usd", ["non nettable value", "blocked stock value",
                                                          "value at risk"], "usd"),
    ("Expiring 30d Qty", "expiring_30d_qty", ["expiring soon", "short dated stock", "expiring in 30 days"], "number"),
]
DIMENSIONS = [
    ("Snapshot Date", "source.snapshot_date", "Snapshot date (inventory is semi-additive over this dimension)",
     ["date", "as of date", "inventory date"]),
    ("ERP", "source.source_system", "ERP instance code (JDE_APAC, JDE_AMER, JDE_EMEA, ORA_INTL, ORA_AMER, SAP_S4)",
     ["source system", "erp instance", "system"]),
    ("ERP Name", "dim_erp_source.source_name", "ERP instance name", ["erp name", "source name", "instance"]),
    ("Category", "source.inventory_category", "Inventory category FG / RM / WIP",
     ["inventory category", "stock category", "FG RM WIP"]),
    ("Holding Type", "source.holding_type", "CUSTOMER_CONSIGNMENT (field stock at a customer) or INTERNAL",
     ["holding", "consignment or internal", "ownership location"]),
    ("Customer", "dim_customer.customer_name", "Customer holding the stock in that ERP (Company-held for internal)",
     ["account", "hospital", "consignment customer"]),
    ("Global Customer", "coalesce(dim_customer.global_customer_name, dim_customer.customer_name)",
     "Governed cross-ERP customer (GC-…); internal / unresolved members keep their own name",
     ["global account", "customer group", "conformed customer"]),
    ("Item", "dim_item.item_number", "Item number in its ERP (JDE 2nd item, Oracle segment1, SAP MATNR)",
     ["item number", "material", "sku"]),
    ("Franchise", "dim_item.franchise", "Product franchise (Knee, Hip, Extremities, Trauma, Spine, …)",
     ["product line", "franchise", "business line"]),
]


def _y(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_yaml(catalog: str, gold: str) -> str:
    g = f"{catalog}.{gold}"
    lines = [
        "version: 1.1",
        f"source: {g}.fact_inventory_snapshot_daily",
        "comment: " + _y("Governed multi-ERP inventory on hand and nettable inventory (FG/RM/WIP) at customer x item. "
                         "Quantities and values are semi-additive over Snapshot Date: grouped by date each measure is "
                         "that day's stock; without Snapshot Date it returns the LAST snapshot date in the filter "
                         "(period-end), never a sum across days. Nettable % is value-weighted."),
        "joins:",
        "  - name: dim_item",
        f"    source: {g}.dim_item",
        "    'on': source.item_key = dim_item.item_key",
        "  - name: dim_customer",
        f"    source: {g}.dim_customer",
        "    'on': source.customer_key = dim_customer.customer_key",
        "  - name: dim_erp_source",
        f"    source: {g}.dim_erp_source",
        "    'on': source.source_system = dim_erp_source.source_system",
        "dimensions:",
    ]
    for name, expr, comment, syn in DIMENSIONS:
        lines += [f"  - name: {name}", f"    expr: {_y(expr)}", f"    comment: {_y(comment)}",
                  "    synonyms: [" + ", ".join(_y(s) for s in syn) + "]"]
    lines.append("measures:")
    for name, col, syn, fmt in ADDITIVE:
        lines += [f"  - name: {name}", f"    expr: SUM(source.{col})",
                  f"    comment: {_y(f'Sum of {col} on the snapshot date (semi-additive over time: last date)')}",
                  "    synonyms: [" + ", ".join(_y(s) for s in syn) + "]"]
        if fmt == "usd":
            lines += ["    format:", "      type: currency", "      currency_code: USD",
                      "      decimal_places: {type: exact, places: 2}"]
        else:
            lines += ["    format:", "      type: number", "      decimal_places: {type: max, places: 4}"]
        lines += ["    window:", "      - order: Snapshot Date", "        range: current", "        semiadditive: last"]
    lines += ["  - name: Nettable %",
              "    expr: " + _y("MEASURE(`Nettable Value USD`) / MEASURE(`On Hand Value USD`)"),
              "    comment: " + _y("Share of on-hand value that is nettable (value-weighted, divide last)"),
              "    synonyms: [\"nettable share\", \"nettable percent\", \"usable share\"]",
              "    format:", "      type: percentage", "      decimal_places: {type: max, places: 1}"]
    return "\n".join(lines) + "\n"


def ddl_sql(catalog: str, gold: str) -> str:
    return (f"CREATE OR REPLACE VIEW {ddl.fq(catalog, gold, VIEW)}\nWITH METRICS\nLANGUAGE YAML\nAS $$\n"
            f"{render_yaml(catalog, gold)}$$")


def _d(v) -> Decimal:
    return Decimal(str(v)) if v is not None else Decimal(0)


def prove(eng, catalog: str, gold: str, day: str | None) -> list[str]:
    fq_mv, fq_f = ddl.fq(catalog, gold, VIEW), ddl.fq(catalog, gold, "fact_inventory_snapshot_daily")
    latest = eng.execute(f"SELECT max(snapshot_date) AS d FROM {fq_f}")[0]["d"]
    day = day or str(latest)
    meas = ", ".join(f"MEASURE(`{n}`) AS `{n}`" for n, *_ in ADDITIVE) + ", MEASURE(`Nettable %`) AS `Nettable %`"
    facts = ", ".join(f"sum({c}) AS `{n}`" for n, c, *_ in ADDITIVE) + \
        ", sum(nettable_value_usd) / sum(on_hand_value_usd) AS `Nettable %`"
    problems = []
    rows = []
    for label, mv_sql, f_sql, params in [
        (f"total {day}", f"SELECT {meas} FROM {fq_mv} WHERE `Snapshot Date` = :d",
         f"SELECT {facts} FROM {fq_f} WHERE snapshot_date = :d", {"d": day}),
        (f"latest date ({latest}), no date filter", f"SELECT {meas} FROM {fq_mv}",
         f"SELECT {facts} FROM {fq_f} WHERE snapshot_date = (SELECT max(snapshot_date) FROM {fq_f})", None),
    ]:
        mv = eng.execute(mv_sql, params)[0]
        fa = eng.execute(f_sql, params)[0]
        for n in list(mv):
            a, b = _d(mv[n]), _d(fa[n])
            ok = abs(a - b) <= (Decimal("1e-9") if n == "Nettable %" else Decimal(0))
            rows.append([label, n, f"{a:,.4f}" if n != "Nettable %" else f"{a:.6f}",
                         f"{b:,.4f}" if n != "Nettable %" else f"{b:.6f}", "OK" if ok else "MISMATCH"])
            if not ok:
                problems.append(f"{label} {n}: view {a} != fact {b}")
    cm.print_table(["scope", "measure", "metric view", "fact", "match"], rows,
                   title=f"{catalog}.{gold}.{VIEW} vs the fact")
    grp_mv = eng.execute(f"SELECT `ERP`, `Category`, MEASURE(`On Hand Qty`) AS q, MEASURE(`On Hand Value USD`) AS v "
                         f"FROM {fq_mv} WHERE `Snapshot Date` = :d GROUP BY ALL", {"d": day})
    grp_f = eng.execute(f"SELECT source_system AS `ERP`, inventory_category AS `Category`, sum(on_hand_qty) AS q, "
                        f"sum(on_hand_value_usd) AS v FROM {fq_f} WHERE snapshot_date = :d GROUP BY ALL", {"d": day})
    a = {(r["ERP"], r["Category"]): (_d(r["q"]), _d(r["v"])) for r in grp_mv}
    b = {(r["ERP"], r["Category"]): (_d(r["q"]), _d(r["v"])) for r in grp_f}
    if a != b:
        problems.append(f"per ERP x category on {day}: view {len(a)} groups != fact {len(b)} groups or values differ")
    cm.log("proof", f"per ERP x category on {day}: {len(a)} groups, {'identical' if a == b else 'DIFFERENT'}")
    for dim in [d[0] for d in DIMENSIONS]:
        n = eng.execute(f"SELECT count(*) AS n FROM (SELECT `{dim}`, MEASURE(`On Hand Qty`) AS q FROM {fq_mv} "
                        f"WHERE `Snapshot Date` = :d GROUP BY ALL)", {"d": day})[0]["n"]
        if int(n) == 0:
            problems.append(f"dimension {dim} returns no groups")
    return problems


def main(argv: list[str] | None = None) -> None:
    ap = cm.parser(__doc__.splitlines()[0])
    ap.add_argument("--proof-date", default=None, help="snapshot date for the proof (default: history end)")
    ap.add_argument("--history-end", default=None)
    args = cm.parse(ap, argv)
    if not args.warehouse_id:
        raise ValueError("--warehouse-id is required")
    w = cm.workspace_client(args.profile)
    eng = WarehouseEngine(w, args.warehouse_id)
    eng.execute(ddl_sql(args.catalog, args.gold_schema))
    cm.log("metric_view", f"CREATE OR REPLACE VIEW {args.catalog}.{args.gold_schema}.{VIEW} WITH METRICS (YAML 1.1)")
    problems = prove(eng, args.catalog, args.gold_schema, args.proof_date or args.history_end)
    if problems:
        raise RuntimeError("metric view proof failed:\n  " + "\n  ".join(problems))
    from src.setup.init_reference import upsert_settings

    upsert_settings(eng, args.catalog, args.gold_schema, {"metric_view": f"{args.catalog}.{args.gold_schema}.{VIEW}"})
    cm.log("ok", "metric view created; totals equal the fact")


if __name__ == "__main__":
    main()

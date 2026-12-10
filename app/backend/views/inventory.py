"""Inventory read views (overview, trend, snapshot grid + CSV + row drill-down, customers, items).

Every view reports one ``snapshot_date`` (the fact is semi-additive over time: quantities and values add across
ERPs, customers, items and categories, never across dates). Trends read the daily aggregate. All SQL is portable
(``core.sqlq``) and runs unchanged on Lakebase, the warehouse and the shipped snapshot.
"""
from __future__ import annotations

from typing import Any

from backend.core import catalog
from backend.core.jsonutil import number
from backend.core.reader import SnapshotTier, Tier
from backend.core.sqlq import Where, limit_offset, order_by
from backend.views.common import (HISTORY_DAYS, InvFilters, as_date, category_order, days_before, kpis_from, pct,
                                  resolve_date, sums, zero_nulls)

FACT = "fact_inventory_snapshot_daily"
EXTRA_COLUMNS = {"customer_name": "c.customer_name", "item_number": "i.item_number",
                 "item_description": "i.item_description", "franchise": "i.franchise", "source_name": "e.source_name"}
EXPORT_CAP = 50_000
MAX_PAGE_SIZE = 500
DETAIL_ROW_CAP = 5_000
LOTS_CAP = 2_000


def fact_columns() -> list[str]:
    return catalog.fact_columns()


def sort_whitelist() -> dict[str, str]:
    """Every fact column plus the joined display columns — anything else is rejected (400)."""
    return {**{c: f"f.{c}" for c in fact_columns()}, **EXTRA_COLUMNS}


FACT_PK_TIEBREAK = ("f.source_system", "f.customer_key", "f.item_key", "f.inventory_category")
_JOINS = (" LEFT JOIN {dim_customer} c ON c.customer_key = f.customer_key"
          " LEFT JOIN {dim_item} i ON i.item_key = f.item_key"
          " LEFT JOIN {dim_erp_source} e ON e.source_system = f.source_system")


def _select_rows() -> str:
    return ", ".join([f"f.{c}" for c in fact_columns()] + [f"{expr} AS {alias}" for alias, expr in EXTRA_COLUMNS.items()])


def _sources(t: Tier) -> list[dict]:
    return t.query("SELECT e.source_system, e.source_name, e.platform, e.release, e.region, e.org_count, "
                   "e.latest_extract_date, e.sort_order FROM {dim_erp_source} e ORDER BY e.sort_order, e.source_system")


# --------------------------------------------------------------------------------------------- overview

def _overview_kpis(k: dict) -> dict[str, Any]:
    return {
        "on_hand_value_usd": number(k.get("on_hand_value_usd") or 0, "on_hand_value_usd"),
        "nettable_value_usd": number(k.get("nettable_value_usd") or 0, "nettable_value_usd"),
        "non_nettable_value_usd": number(k.get("non_nettable_value_usd") or 0, "non_nettable_value_usd"),
        "nettable_pct": pct(k.get("nettable_value_usd"), k.get("on_hand_value_usd")),
        "on_hand_qty": number(k.get("on_hand_qty") or 0, "on_hand_qty"),
        "nettable_qty": number(k.get("nettable_qty") or 0, "nettable_qty"),
        "expiring_30d_qty": number(k.get("expiring_30d_qty") or 0, "expiring_30d_qty"),
        "customers": int(k.get("customers") or 0), "items": int(k.get("items") or 0),
        "rows": int(k.get("row_count") or 0),
    }


def overview(t: Tier, date: str | None, source_systems: list[str], categories: list[str]) -> dict[str, Any]:
    d = resolve_date(t, date)
    out: dict[str, Any] = {"date": d, "kpis": _overview_kpis({}), "matrix": [], "by_status": [], "by_holding": [],
                           "freshness": []}
    if d is None:
        return out
    w = Where().eq("f.snapshot_date", as_date(d))
    InvFilters(source_systems=source_systems, categories=categories).apply(w, c=None, i=None)
    where, params = w.sql(), w.params
    statuses = catalog.stock_statuses()
    status_sql = ", ".join(
        [f"COALESCE(SUM(f.{s['fact_column']}), 0) AS q_{s['stock_status'].lower()}" for s in statuses]
        + [f"COALESCE(SUM(CASE WHEN f.on_hand_qty <> 0 THEN f.{s['fact_column']} * f.on_hand_value_usd / f.on_hand_qty "
           f"ELSE 0 END), 0) AS v_{s['stock_status'].lower()}" for s in statuses])
    fw = Where().eq("a.snapshot_date", as_date(d))
    if source_systems:
        fw.in_("a.source_system", source_systems)
    res = t.many({
        "kpis": (f"SELECT {sums()}, COUNT(DISTINCT CASE WHEN f.holding_type <> 'INTERNAL' THEN f.customer_key END) "
                 f"AS customers, COUNT(DISTINCT f.item_key) AS items, COUNT(*) AS row_count FROM {{{FACT}}} f{where}",
                 params, {"customers": "BIGINT", "items": "BIGINT", "row_count": "BIGINT"}),
        "matrix": (f"SELECT f.source_system, f.inventory_category AS category, "
                   f"{sums(columns=('on_hand_qty', 'nettable_qty', 'on_hand_value_usd', 'nettable_value_usd'))} "
                   f"FROM {{{FACT}}} f{where} GROUP BY f.source_system, f.inventory_category", params),
        "status": (f"SELECT {status_sql} FROM {{{FACT}}} f{where}", params,
                   {**{f"q_{s['stock_status'].lower()}": "DECIMAL" for s in statuses},
                    **{f"v_{s['stock_status'].lower()}": "DECIMAL" for s in statuses}}),
        "holding": (f"SELECT f.holding_type, {sums(columns=('on_hand_value_usd', 'nettable_value_usd'))} "
                    f"FROM {{{FACT}}} f{where} GROUP BY f.holding_type ORDER BY f.holding_type", params),
        "freshness": ("SELECT a.source_system, a.status, a.effective_extract_date FROM {snapshot_load_audit} a"
                      + fw.sql() + " ORDER BY a.source_system", fw.params),
        "sources": ("SELECT e.source_system, e.sort_order FROM {dim_erp_source} e", None),
    })
    out["kpis"] = _overview_kpis(res["kpis"][0] if res["kpis"] else {})
    sort = {r["source_system"]: (r.get("sort_order") if r.get("sort_order") is not None else 99) for r in res["sources"]}
    cat = category_order()
    out["matrix"] = sorted(
        ({**zero_nulls(r), "nettable_pct": pct(r.get("nettable_value_usd"), r.get("on_hand_value_usd"))}
         for r in res["matrix"]),
        key=lambda r: (sort.get(r["source_system"], 99), r["source_system"], cat.get(r["category"], 9)))
    srow = res["status"][0] if res["status"] else {}
    out["by_status"] = [{"stock_status": s["stock_status"], "label": s["label"],
                         "qty": number(srow.get(f"q_{s['stock_status'].lower()}") or 0, "qty"),
                         "value_usd_est": number(srow.get(f"v_{s['stock_status'].lower()}") or 0, "value_usd")}
                        for s in statuses]
    out["by_holding"] = [zero_nulls(r, ("on_hand_value_usd", "nettable_value_usd")) for r in res["holding"]]
    out["freshness"] = sorted(res["freshness"], key=lambda r: (sort.get(r["source_system"], 99), r["source_system"]))
    return out


# --------------------------------------------------------------------------------------------- trend

def trend(t: Tier, date_from: str | None, date_to: str | None, source_systems: list[str], categories: list[str],
          holdings: list[str]) -> dict[str, Any]:
    latest = t.latest_date()
    to = date_to or latest
    if to is None:
        t.note("no snapshot has been loaded yet")
        return {"from": date_from, "to": None, "series": [], "by_source": []}
    frm = date_from or days_before(to, HISTORY_DAYS - 1)
    w = Where().cmp("a.snapshot_date", ">=", as_date(frm)).cmp("a.snapshot_date", "<=", as_date(to))
    if source_systems:
        w.in_("a.source_system", source_systems)
    if categories:
        w.in_("a.inventory_category", categories)
    if holdings:
        w.in_("a.holding_type", holdings)
    measures = ("on_hand_qty", "nettable_qty", "on_hand_value_usd", "nettable_value_usd", "non_nettable_value_usd")
    res = t.many({
        "series": (f"SELECT a.snapshot_date AS snap_date, {sums('a', measures)}, "
                   f"MAX(CASE WHEN a.is_carried_forward THEN 1 ELSE 0 END) AS carried_forward "
                   f"FROM {{agg_inventory_daily}} a{w.sql()} GROUP BY a.snapshot_date ORDER BY 1", w.params,
                   {"snap_date": "DATE", "carried_forward": "BOOLEAN"}),
        "by_source": (f"SELECT a.snapshot_date AS snap_date, a.source_system, "
                      f"{sums('a', ('on_hand_value_usd', 'nettable_value_usd'))} "
                      f"FROM {{agg_inventory_daily}} a{w.sql()} GROUP BY a.snapshot_date, a.source_system ORDER BY 1, 2",
                      w.params, {"snap_date": "DATE"}),
    })
    series = [{"date": r.pop("snap_date"), **zero_nulls(r, measures)} for r in res["series"]]
    for r in series:
        r["carried_forward"] = bool(r.get("carried_forward"))
    by_source = [{"date": r.pop("snap_date"), **r} for r in res["by_source"]]
    if isinstance(t, SnapshotTier) and latest and frm < days_before(latest, HISTORY_DAYS - 1):
        t.note(f"the shipped snapshot keeps the daily aggregates of the last {HISTORY_DAYS} days only")
    return {"from": frm, "to": to, "series": series, "by_source": by_source}


# --------------------------------------------------------------------------------------------- snapshot grid

def _snapshot_where(d: str, f: InvFilters) -> Where:
    return f.apply(Where().eq("f.snapshot_date", as_date(d)))


def snapshot_page(t: Tier, date: str | None, filters: InvFilters, sort: str, direction: str, page: int,
                  page_size: int) -> dict[str, Any]:
    d = resolve_date(t, date)
    empty_totals = {k: 0.0 for k in ("on_hand_qty", "nettable_qty", "non_nettable_qty", "on_hand_value_usd",
                                     "nettable_value_usd")}
    if d is None:
        return {"date": None, "total": 0, "page": page, "page_size": page_size, "totals": empty_totals, "rows": []}
    w = _snapshot_where(d, filters)
    order = order_by(sort, direction, sort_whitelist(), FACT_PK_TIEBREAK)
    tot_cols = tuple(empty_totals)
    res = t.many({
        "rows": (f"SELECT {_select_rows()} FROM {{{FACT}}} f{_JOINS}{w.sql()}{order}"
                 f"{limit_offset(page_size, (page - 1) * page_size)}", w.params),
        "totals": (f"SELECT COUNT(*) AS n, {sums(columns=tot_cols)} FROM {{{FACT}}} f{_JOINS}{w.sql()}", w.params,
                   {"n": "BIGINT"}),
    })
    tot = res["totals"][0] if res["totals"] else {}
    return {"date": d, "total": int(tot.get("n") or 0), "page": page, "page_size": page_size,
            "totals": {k: number(tot.get(k) or 0, k) for k in tot_cols}, "rows": res["rows"]}


def snapshot_export(t: Tier, date: str | None, filters: InvFilters, sort: str, direction: str) -> dict[str, Any]:
    d = resolve_date(t, date)
    if d is None:
        return {"date": None, "columns": fact_columns() + list(EXTRA_COLUMNS), "rows": [], "truncated": False}
    w = _snapshot_where(d, filters)
    order = order_by(sort, direction, sort_whitelist(), FACT_PK_TIEBREAK)
    rows = t.query(f"SELECT {_select_rows()} FROM {{{FACT}}} f{_JOINS}{w.sql()}{order}{limit_offset(EXPORT_CAP + 1)}",
                   w.params)
    truncated = len(rows) > EXPORT_CAP
    if truncated:
        t.note(f"export capped at {EXPORT_CAP:,} rows")
    return {"date": d, "columns": fact_columns() + list(EXTRA_COLUMNS), "rows": rows[:EXPORT_CAP],
            "truncated": truncated}


def snapshot_row(t: Tier, date: str | None, source_system: str, customer_key: str, item_key: str,
                 category: str) -> dict[str, Any]:
    d = resolve_date(t, date)
    out: dict[str, Any] = {"date": d, "row": None, "status_breakdown": [], "history": [], "lots": [], "lots_note": ""}
    key = Where("k").eq("f.source_system", source_system).eq("f.customer_key", customer_key) \
        .eq("f.item_key", item_key).eq("f.inventory_category", category)
    lot_w = Where("p").eq("p.source_system", source_system).eq("p.customer_key", customer_key) \
        .eq("p.item_key", item_key).eq("p.inventory_category", category)
    items: dict[str, tuple] = {
        "lots": ("SELECT p.snapshot_date AS snap_date, p.org_code, p.location_code, p.lot_number, p.lot_expiry_date, "
                 "p.stock_status, p.source_status_code, p.qty, p.value_usd FROM {inv_position_latest} p"
                 + lot_w.sql() + " ORDER BY p.lot_expiry_date ASC NULLS LAST, p.org_code, p.location_code, "
                 "p.lot_number, p.stock_status" + limit_offset(LOTS_CAP), lot_w.params, {"snap_date": "DATE"}),
        "positions_date": ("SELECT MAX(p.snapshot_date) AS snap_date FROM {inv_position_latest} p", None,
                           {"snap_date": "DATE"}),
    }
    if d is not None:
        rw = Where("r").eq("f.snapshot_date", as_date(d))
        rw.parts += key.parts
        rw.params.update(key.params)
        hw = Where("h").cmp("f.snapshot_date", ">=", as_date(days_before(d, HISTORY_DAYS - 1))) \
            .cmp("f.snapshot_date", "<=", as_date(d))
        hw.parts += key.parts
        hw.params.update(key.params)
        items["row"] = (f"SELECT {_select_rows()}, c.customer_type, c.global_customer_name FROM {{{FACT}}} f{_JOINS}"
                        f"{rw.sql()}", rw.params)
        items["history"] = (f"SELECT f.snapshot_date AS snap_date, f.on_hand_qty, f.nettable_qty FROM {{{FACT}}} f"
                            f"{hw.sql()} ORDER BY f.snapshot_date", hw.params, {"snap_date": "DATE"})
    res = t.many(items)
    row = (res.get("row") or [None])[0]
    out["row"] = row
    out["history"] = [{"date": r["snap_date"], "on_hand_qty": r["on_hand_qty"], "nettable_qty": r["nettable_qty"]}
                      for r in res.get("history") or []]
    if row is not None:
        rules = t.query("SELECT r.stock_status, r.is_nettable FROM {ref_nettable_rule} r WHERE r.rule_version = :rv "
                        "AND r.source_system = :s AND r.holding_type = :h",
                        {"rv": row.get("rule_version"), "s": source_system, "h": row.get("holding_type")})
        nettable = {r["stock_status"]: bool(r["is_nettable"]) for r in rules}
        if not rules:
            t.note(f"rule version {row.get('rule_version')} is not in ref_nettable_rule — nettability unknown")
        out["status_breakdown"] = [
            {"stock_status": s["stock_status"], "label": s["label"], "qty": number(row.get(s["fact_column"]) or 0, "qty"),
             "is_nettable": nettable.get(s["stock_status"])} for s in catalog.stock_statuses()]
    pos_date = (res["positions_date"] or [{}])[0].get("snap_date")
    lots = res["lots"]
    if d is not None and pos_date == d:
        out["lots"] = [{k: v for k, v in r.items() if k != "snap_date"} for r in lots]
        out["lots_note"] = (f"{len(out['lots'])} lot position(s) from inv_position_latest (snapshot {pos_date})"
                            + (f", capped at {LOTS_CAP}" if len(lots) >= LOTS_CAP else ""))
    elif pos_date:
        out["lots_note"] = (f"Lot-level positions are kept for the latest snapshot date only ({pos_date}); "
                            f"{d} has no lot detail.")
    else:
        out["lots_note"] = "No lot-level positions are available on this tier."
    return out


# --------------------------------------------------------------------------------------------- customers

def customers(t: Tier, date: str | None, source_systems: list[str], q: str | None, include_internal: bool,
              page: int, page_size: int) -> dict[str, Any]:
    d = resolve_date(t, date)
    if d is None:
        return {"date": None, "total": 0, "page": page, "page_size": page_size, "rows": []}
    w = Where().eq("f.snapshot_date", as_date(d))
    if source_systems:
        w.in_("f.source_system", source_systems)
    if not include_internal:
        w.raw("f.holding_type <> 'INTERNAL'")
    if q and q.strip():
        w.like_any(["f.customer_key", "c.customer_name", "c.global_customer_name", "c.global_customer_id"], q)
    group = ("f.customer_key, f.source_system, c.customer_name, c.global_customer_id, c.global_customer_name, "
             "c.country, c.customer_type")
    join = " LEFT JOIN {dim_customer} c ON c.customer_key = f.customer_key"
    res = t.many({
        "rows": (f"SELECT {group}, COUNT(DISTINCT f.item_key) AS items, {sums()} FROM {{{FACT}}} f{join}{w.sql()} "
                 f"GROUP BY {group} ORDER BY SUM(f.on_hand_value_usd) DESC NULLS LAST, f.customer_key"
                 f"{limit_offset(page_size, (page - 1) * page_size)}", w.params, {"items": "BIGINT"}),
        "total": (f"SELECT COUNT(DISTINCT f.customer_key) AS n FROM {{{FACT}}} f{join}{w.sql()}", w.params,
                  {"n": "BIGINT"}),
    })
    rows = [{k: r.get(k) for k in ("customer_key", "customer_name", "source_system", "global_customer_id",
                                    "global_customer_name", "country", "customer_type", "items", "on_hand_qty",
                                    "nettable_qty", "on_hand_value_usd", "nettable_value_usd", "expiring_30d_qty",
                                    "expired_qty")} for r in res["rows"]]
    return {"date": d, "total": int((res["total"] or [{}])[0].get("n") or 0), "page": page, "page_size": page_size,
            "rows": rows}


def customer_detail(t: Tier, customer_key: str, date: str | None) -> dict[str, Any]:
    d = resolve_date(t, date)
    dim_cols = list(catalog.spec("dim_customer").columns)
    items: dict[str, tuple] = {
        "dim": (f"SELECT {', '.join('c.' + c for c in dim_cols)} FROM {{dim_customer}} c WHERE c.customer_key = :ck",
                {"ck": customer_key}),
    }
    if d is not None:
        p = {"ck": customer_key, "d": as_date(d)}
        items["kpis"] = (f"SELECT {sums()}, COUNT(DISTINCT f.item_key) AS items, COUNT(*) AS row_count "
                         f"FROM {{{FACT}}} f WHERE f.snapshot_date = :d AND f.customer_key = :ck", p,
                         {"items": "BIGINT", "row_count": "BIGINT"})
        items["items"] = (f"SELECT {_select_rows()}, c.customer_type FROM {{{FACT}}} f{_JOINS} "
                          f"WHERE f.snapshot_date = :d AND f.customer_key = :ck "
                          f"ORDER BY f.on_hand_value_usd DESC NULLS LAST, f.item_key, f.inventory_category"
                          f"{limit_offset(DETAIL_ROW_CAP)}", p)
        items["siblings"] = (
            f"SELECT c.customer_key, c.customer_name, c.source_system, c.global_customer_id, c.country, c.customer_type, "
            f"{sums(columns=('on_hand_qty', 'nettable_qty', 'on_hand_value_usd', 'nettable_value_usd'))} "
            f"FROM {{dim_customer}} c LEFT JOIN {{{FACT}}} f ON f.customer_key = c.customer_key AND f.snapshot_date = :d "
            f"WHERE c.global_customer_id = (SELECT c2.global_customer_id FROM {{dim_customer}} c2 "
            f"WHERE c2.customer_key = :ck) AND c.customer_key <> :ck "
            f"GROUP BY c.customer_key, c.customer_name, c.source_system, c.global_customer_id, c.country, c.customer_type "
            f"ORDER BY c.source_system, c.customer_key", p)
    res = t.many(items)
    dim = (res["dim"] or [None])[0]
    if dim is None:
        t.note(f"customer {customer_key} is not in dim_customer")
    k = (res.get("kpis") or [{}])[0]
    return {"date": d, "customer": dim,
            "kpis": kpis_from(k, {"items": int(k.get("items") or 0), "customers": 1 if k.get("row_count") else 0,
                                  "rows": int(k.get("row_count") or 0)}),
            "items": res.get("items") or [], "siblings": res.get("siblings") or []}


# --------------------------------------------------------------------------------------------- items

def items(t: Tier, date: str | None, source_systems: list[str], categories: list[str], q: str | None,
          page: int, page_size: int) -> dict[str, Any]:
    d = resolve_date(t, date)
    if d is None:
        return {"date": None, "total": 0, "page": page, "page_size": page_size, "rows": []}
    w = Where().eq("f.snapshot_date", as_date(d))
    if source_systems:
        w.in_("f.source_system", source_systems)
    if categories:
        w.in_("f.inventory_category", categories)
    if q and q.strip():
        w.like_any(["f.item_key", "i.item_number", "i.item_description", "i.global_item_id"], q)
    group = ("f.item_key, i.item_number, i.item_description, f.source_system, i.inventory_category, i.franchise, "
             "i.global_item_id")
    join = " LEFT JOIN {dim_item} i ON i.item_key = f.item_key"
    measures = ("on_hand_qty", "nettable_qty", "on_hand_value_usd", "nettable_value_usd")
    res = t.many({
        "rows": (f"SELECT {group}, COUNT(DISTINCT CASE WHEN f.holding_type <> 'INTERNAL' THEN f.customer_key END) "
                 f"AS customers, {sums(columns=measures)} FROM {{{FACT}}} f{join}{w.sql()} GROUP BY {group} "
                 f"ORDER BY SUM(f.on_hand_value_usd) DESC NULLS LAST, f.item_key"
                 f"{limit_offset(page_size, (page - 1) * page_size)}", w.params, {"customers": "BIGINT"}),
        "total": (f"SELECT COUNT(DISTINCT f.item_key) AS n FROM {{{FACT}}} f{join}{w.sql()}", w.params, {"n": "BIGINT"}),
    })
    rows = [{k: r.get(k) for k in ("item_key", "item_number", "item_description", "source_system",
                                    "inventory_category", "franchise", "global_item_id", "customers", *measures)}
            for r in res["rows"]]
    return {"date": d, "total": int((res["total"] or [{}])[0].get("n") or 0), "page": page, "page_size": page_size,
            "rows": rows}


def item_detail(t: Tier, item_key: str, date: str | None) -> dict[str, Any]:
    d = resolve_date(t, date)
    dim_cols = list(catalog.spec("dim_item").columns)
    items_: dict[str, tuple] = {
        "dim": (f"SELECT {', '.join('i.' + c for c in dim_cols)} FROM {{dim_item}} i WHERE i.item_key = :ik",
                {"ik": item_key}),
    }
    if d is not None:
        p = {"ik": item_key, "d": as_date(d)}
        items_["kpis"] = (f"SELECT {sums()}, COUNT(DISTINCT CASE WHEN f.holding_type <> 'INTERNAL' THEN f.customer_key "
                          f"END) AS customers, COUNT(*) AS row_count FROM {{{FACT}}} f "
                          f"WHERE f.snapshot_date = :d AND f.item_key = :ik", p,
                          {"customers": "BIGINT", "row_count": "BIGINT"})
        items_["by_customer"] = (
            f"SELECT {_select_rows()}, c.customer_type FROM {{{FACT}}} f{_JOINS} "
            f"WHERE f.snapshot_date = :d AND f.item_key = :ik "
            f"ORDER BY f.on_hand_value_usd DESC NULLS LAST, f.customer_key, f.inventory_category"
            f"{limit_offset(DETAIL_ROW_CAP)}", p)
        items_["global"] = (
            f"SELECT i.source_system, i.item_key, i.item_number, "
            f"{sums(columns=('on_hand_qty', 'nettable_qty', 'on_hand_value_usd'))} "
            f"FROM {{dim_item}} i LEFT JOIN {{{FACT}}} f ON f.item_key = i.item_key AND f.snapshot_date = :d "
            f"WHERE i.global_item_id = (SELECT i2.global_item_id FROM {{dim_item}} i2 WHERE i2.item_key = :ik) "
            f"GROUP BY i.source_system, i.item_key, i.item_number ORDER BY i.source_system, i.item_key", p)
        hp = {"ik": item_key, "from": as_date(days_before(d, HISTORY_DAYS - 1)), "to": as_date(d)}
        items_["history"] = (f"SELECT f.snapshot_date AS snap_date, {sums(columns=('on_hand_qty', 'nettable_qty'))} "
                             f"FROM {{{FACT}}} f WHERE f.item_key = :ik AND f.snapshot_date >= :from "
                             f"AND f.snapshot_date <= :to GROUP BY f.snapshot_date ORDER BY 1", hp,
                             {"snap_date": "DATE"})
    res = t.many(items_)
    dim = (res["dim"] or [None])[0]
    if dim is None:
        t.note(f"item {item_key} is not in dim_item")
    k = (res.get("kpis") or [{}])[0]
    return {"date": d, "item": dim,
            "kpis": kpis_from(k, {"customers": int(k.get("customers") or 0), "rows": int(k.get("row_count") or 0)}),
            "by_customer": res.get("by_customer") or [],
            "global": (res.get("global") or []) if (dim and dim.get("global_item_id")) else [],
            "history": [{"date": r["snap_date"], "on_hand_qty": r["on_hand_qty"], "nettable_qty": r["nettable_qty"]}
                        for r in res.get("history") or []]}

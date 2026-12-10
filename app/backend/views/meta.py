"""``/api/meta``: latest date, available dates, ERP sources, categories, holding types, stock statuses, rule version."""
from __future__ import annotations

from typing import Any

from backend.core import catalog
from backend.core.reader import SnapshotTier, Tier


def meta(t: Tier) -> dict[str, Any]:
    res = t.many({
        "dates": ("SELECT DISTINCT a.snapshot_date AS snap_date FROM {agg_inventory_daily} a ORDER BY 1 DESC", None,
                  {"snap_date": "DATE"}),
        "sources": ("SELECT e.source_system, e.source_name, e.platform, e.release, e.region, e.latest_extract_date, "
                    "e.sort_order FROM {dim_erp_source} e ORDER BY e.sort_order, e.source_system", None),
        "statuses": ("SELECT s.stock_status, s.precedence, s.label, s.fact_column FROM {dim_stock_status} s "
                     "ORDER BY s.precedence", None),
        "rule_version": ("SELECT MAX(r.rule_version) AS v FROM {ref_nettable_rule} r", None, {"v": "INT"}),
    })
    dates = [r["snap_date"] for r in res["dates"] if r.get("snap_date")]
    latest = dates[0] if dates else t.latest_date()
    statuses = res["statuses"] or [dict(s) for s in catalog.stock_statuses()]
    fact_dates = [latest] if isinstance(t, SnapshotTier) and latest else dates
    return {"latest_date": latest, "dates": dates, "fact_dates": fact_dates, "sources": res["sources"],
            "categories": list(catalog.categories()), "holding_types": list(catalog.holding_types()),
            "stock_statuses": statuses,
            "uc_rule_version": (res["rule_version"] or [{}])[0].get("v")}

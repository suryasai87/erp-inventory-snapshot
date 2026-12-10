"""Reference data (gold schema, ref_*): source systems, category and status maps (seeded from each ERP's own
code lists), governed cross-references, nettable rules v1, plus the static dims dim_stock_status / dim_date.

The maps are the pipeline's decode rules as DATA (contracts/SNAPSHOT_FACT_DESIGN.md §3/§4) — the SQL never
hard-codes a source code → status or category.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from . import constants as C
from .master import Master
from .oracle import default_rule_rows

CATEGORY_MAP = {
    "JDE_E1": ("IMGLPT", [("FG01", "FG", "Finished goods — implants and kits"),
                          ("FG02", "FG", "Finished goods — instruments"),
                          ("RM01", "RM", "Raw material — bar stock and polymers"),
                          ("PK01", "RM", "Packaging components"),
                          ("WP01", "WIP", "Work in process — unfinished components")]),
    "ORACLE_EBS": ("item_type", [("FG", "FG", "Finished good"), ("K", "FG", "Kit"),
                                 ("P", "RM", "Purchased item / raw material"), ("SA", "WIP", "Subassembly")]),
    "SAP_S4": ("MTART", [("FERT", "FG", "Finished product"), ("HAWA", "FG", "Trading goods"),
                         ("ZIMP", "FG", "Custom: imported implant (Orthova)"), ("ROH", "RM", "Raw materials"),
                         ("VERP", "RM", "Packaging"), ("HALB", "WIP", "Semifinished product")]),
}

STATUS_MAP = {
    "JDE_E1": [("JDE_LOT_STATUS", "", "AVAILABLE", "Blank lot status = approved"),
               ("JDE_LOT_STATUS", "Q", "QUALITY_INSPECTION", "UDC 41/L Q — receipt quality inspection"),
               ("JDE_LOT_STATUS", "I", "QUALITY_INSPECTION", "UDC 41/L I — in inspection"),
               ("JDE_LOT_STATUS", "H", "HOLD", "UDC 41/L H — quality hold"),
               ("JDE_LOT_STATUS", "R", "BLOCKED", "UDC 41/L R — rejected"),
               ("JDE_LOT_STATUS", "M", "BLOCKED", "UDC 41/L M — material review board")],
    "ORACLE_EBS": [("ORA_MATERIAL_STATUS", "Active", "AVAILABLE", "MTL_MATERIAL_STATUSES Active"),
                   ("ORA_MATERIAL_STATUS", "QA Hold", "HOLD", "MTL_MATERIAL_STATUSES QA Hold"),
                   ("ORA_MATERIAL_STATUS", "Quarantine", "BLOCKED", "MTL_MATERIAL_STATUSES Quarantine"),
                   ("ORA_MATERIAL_STATUS", "Inspection", "QUALITY_INSPECTION", "MTL_MATERIAL_STATUSES Inspection"),
                   ("ORA_SUBINV_AVAILABILITY", "2", "NON_NETTABLE_LOCATION",
                    "Subinventory availability_type 2 = non-nettable (applies when no higher-precedence status)")],
    "SAP_S4": [("SAP_STOCK_COLUMN", "LABST", "AVAILABLE", "MARD unrestricted-use stock"),
               ("SAP_STOCK_COLUMN", "CLABS", "AVAILABLE", "MCHB unrestricted-use batch stock"),
               ("SAP_STOCK_COLUMN", "KULAB", "AVAILABLE", "MSKU unrestricted consignment at customer"),
               ("SAP_STOCK_COLUMN", "INSME", "QUALITY_INSPECTION", "MARD stock in quality inspection"),
               ("SAP_STOCK_COLUMN", "CINSM", "QUALITY_INSPECTION", "MCHB stock in quality inspection"),
               ("SAP_STOCK_COLUMN", "KUINS", "QUALITY_INSPECTION", "MSKU consignment in quality inspection"),
               ("SAP_STOCK_COLUMN", "SPEME", "BLOCKED", "MARD blocked stock"),
               ("SAP_STOCK_COLUMN", "CSPEM", "BLOCKED", "MCHB blocked batch stock"),
               ("SAP_STOCK_COLUMN", "EINME", "RESTRICTED", "MARD restricted-use stock"),
               ("SAP_STOCK_COLUMN", "CEINM", "RESTRICTED", "MCHB restricted-use batch stock"),
               ("SAP_STOCK_COLUMN", "KUEIN", "RESTRICTED", "MSKU restricted-use consignment"),
               ("SAP_STOCK_COLUMN", "RETME", "RETURNS", "MARD blocked stock returns"),
               ("SAP_STOCK_COLUMN", "CRETM", "RETURNS", "MCHB blocked batch returns"),
               ("SAP_STOCK_COLUMN", "UMLME", "IN_TRANSIT", "MARD stock in transfer"),
               ("SAP_STOCK_COLUMN", "CUMLM", "IN_TRANSIT", "MCHB batch stock in transfer"),
               ("SAP_SLOC_MRP_INDICATOR", "2", "NON_NETTABLE_LOCATION",
                "MARD.DISKZ 2 = storage location excluded from MRP")],
}

STATUS_LABELS = {"EXPIRED": "Expired lot", "BLOCKED": "Blocked / quarantine / MRB", "HOLD": "Quality hold",
                 "QUALITY_INSPECTION": "In quality inspection", "RESTRICTED": "Restricted use",
                 "RETURNS": "Blocked returns", "IN_TRANSIT": "Stock in transfer",
                 "NON_NETTABLE_LOCATION": "Non-nettable location", "AVAILABLE": "Available (unrestricted)",
                 "WIP_IN_PROCESS": "In process on open orders"}

DEFAULT_RULES_APPROVER = "system (default nettable rules v1)"
DEFAULT_RULES_SUMMARY = "Version 1 — AVAILABLE is nettable for both holding types; every other status is not"


def ref_source_system() -> pd.DataFrame:
    rows = []
    for s in C.SOURCES:
        name, rel, region, qdec, cdec, sort = C.SOURCE_INFO[s]
        rows.append({"source_system": s, "source_name": name, "platform": C.PLATFORM[s], "release": rel,
                     "region": region, "qty_decimals": qdec, "cost_decimals": cdec,
                     "max_carry_forward_days": C.MAX_CARRY_FORWARD_DAYS, "sort_order": sort})
    return pd.DataFrame(rows)


def ref_item_category_map() -> pd.DataFrame:
    rows = []
    for s in C.SOURCES:
        attr, vals = CATEGORY_MAP[C.PLATFORM[s]]
        for v, cat, desc in vals:
            rows.append({"source_system": s, "source_attribute": attr, "source_value": v, "inventory_category": cat,
                         "description": desc})
    return pd.DataFrame(rows)


def ref_source_status_map() -> pd.DataFrame:
    rows = []
    for s in C.SOURCES:
        for code_type, code, status, desc in STATUS_MAP[C.PLATFORM[s]]:
            rows.append({"source_system": s, "code_type": code_type, "source_code": code, "stock_status": status,
                         "description": desc})
    return pd.DataFrame(rows)


def ref_customer_xref(m: Master) -> pd.DataFrame:
    sc = m.src_customers
    return pd.DataFrame({"source_system": sc["source"], "source_customer_id": sc["source_customer_id"],
                         "global_customer_id": sc["global_customer_id"],
                         "global_customer_name": sc["global_customer_name"]}).reset_index(drop=True)


def ref_item_xref(m: Master) -> pd.DataFrame:
    si = m.src_items
    return pd.DataFrame({"source_system": si["source"], "source_item_id": si["source_item_id"],
                         "global_item_id": si["global_item_id"]}).reset_index(drop=True)


def ref_nettable_rule_v1() -> pd.DataFrame:
    rows = default_rule_rows()
    approved = f"{C.SIM_START.isoformat()}T00:00:00Z"
    return pd.DataFrame([{"rule_version": 1, **r, "approved_by": DEFAULT_RULES_APPROVER, "approved_at": approved,
                          "effective_from": C.SIM_START} for r in rows])


def dim_stock_status() -> pd.DataFrame:
    return pd.DataFrame([{"stock_status": s, "precedence": i + 1, "label": STATUS_LABELS[s],
                          "fact_column": f"{s.lower()}_qty"} for i, s in enumerate(C.STOCK_STATUSES)])


def dim_date(start: dt.date = dt.date(2026, 1, 1), end: dt.date = dt.date(2028, 12, 31)) -> pd.DataFrame:
    rows = []
    d = start
    while d <= end:
        nxt = d + dt.timedelta(days=1)
        rows.append({"date": d, "year": d.year, "quarter": (d.month - 1) // 3 + 1, "month": d.month,
                     "week_of_year": d.isocalendar()[1], "day_of_week": d.isoweekday(),
                     "is_month_end": nxt.month != d.month})
        d = nxt
    return pd.DataFrame(rows)


def static_tables(m: Master) -> dict[str, pd.DataFrame]:
    """Reference tables written by init_reference (ref_fx_rate_daily is time-varying and lands with the extracts)."""
    return {"ref_source_system": ref_source_system(), "ref_item_category_map": ref_item_category_map(),
            "ref_source_status_map": ref_source_status_map(), "ref_customer_xref": ref_customer_xref(m),
            "ref_item_xref": ref_item_xref(m), "ref_nettable_rule": ref_nettable_rule_v1(),
            "dim_stock_status": dim_stock_status(), "dim_date": dim_date()}

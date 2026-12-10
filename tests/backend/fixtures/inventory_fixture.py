"""A small, internally consistent inventory dataset that feeds all three read tiers in the offline tests.

* atomic positions per date are built first; the fact is aggregated from them with rule version 1 (only AVAILABLE is
  nettable), the daily aggregate from the fact, ``inv_position_latest`` = the latest date's positions — so impact
  previews can be checked against the fact exactly;
* values use the Python types a real Postgres returns (``Decimal``, ``date``, ``datetime``, ``bool``);
* ``write_snapshot(dir)`` writes the shipped-snapshot format of contracts/api.md (``manifest.json`` +
  ``<table>.json.gz``), the fact for the latest date only;
* ``pg_load(conn, …)`` creates the serving schema + the app schema (model/lakebase_app.sql, seeded like the setup
  job) in a local PostgreSQL; ``sqlite_load(db)`` fills the fake warehouse.

Covers: six ERPs, INTERNAL / consignment / UNRESOLVED customers, a cross-ERP global customer (GC-00001) and item
(GI-10001), an FG item that also has a WIP row, a carried-forward day (JDE_AMER 2026-12-08), a negative position, lots
expiring within 30 days, expired lots, and non-AVAILABLE statuses on every source.
"""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

D1, D2, LATEST = dt.date(2026, 12, 7), dt.date(2026, 12, 8), dt.date(2026, 12, 9)
DATES = (D1, D2, LATEST)
SOURCES = ("JDE_APAC", "JDE_AMER", "JDE_EMEA", "ORA_INTL", "ORA_AMER", "SAP_S4")
META = {
    "JDE_APAC": ("JD Edwards APAC", "JDE_E1", "9.2", "APAC", "AU10", 0),
    "JDE_AMER": ("JD Edwards Americas 9.0", "JDE_E1", "9.0", "Americas", "M10", 0),
    "JDE_EMEA": ("JD Edwards EMEA 9.1", "JDE_E1", "9.1", "EMEA", "F10", 2),
    "ORA_INTL": ("Oracle International", "ORACLE_EBS", "R12.2", "EMEA", "IE1", 0),
    "ORA_AMER": ("Oracle Americas", "ORACLE_EBS", "R12.2", "Americas", "OUS", 0),
    "SAP_S4": ("SAP S/4HANA", "SAP_S4", "2023", "Global", "1000", 0),
}
STATUSES = (("EXPIRED", 1, "expired_qty", "Expired lot"), ("BLOCKED", 2, "blocked_qty", "Blocked / quarantine / MRB"),
            ("HOLD", 3, "hold_qty", "Quality hold"), ("QUALITY_INSPECTION", 4, "quality_inspection_qty", "In quality inspection"),
            ("RESTRICTED", 5, "restricted_qty", "Restricted use"), ("RETURNS", 6, "returns_qty", "Blocked returns"),
            ("IN_TRANSIT", 7, "in_transit_qty", "Stock in transfer"),
            ("NON_NETTABLE_LOCATION", 8, "non_nettable_location_qty", "Non-nettable location"),
            ("AVAILABLE", 9, "available_qty", "Available (unrestricted)"),
            ("WIP_IN_PROCESS", 10, "wip_in_process_qty", "In process on open orders"))
STATUS_COL = {s[0]: s[2] for s in STATUSES}
ITEMS = {  # suffix → (number, description, category, franchise, uom, lot controlled, unit cost USD, global id)
    "I1": ("HS-300", "Hip stem size 3", "FG", "Hip", "EA", True, Decimal("1200.00"), "GI-10001"),
    "I2": ("KT-110", "Knee trial kit", "FG", "Instruments", "EA", False, Decimal("300.00"), None),
    "I3": ("TI-64", "Titanium bar Ti-6Al-4V", "RM", "Raw materials", "KG", True, Decimal("12.50"), "GI-20001"),
    "I4": ("FC-WIP", "Unsterilized femoral component", "WIP", "Knee", "EA", False, Decimal("450.00"), "GI-30001"),
}
NORTHLAKE = "GC-00001"
SETUP_USER = "setup@example.com"
RUN_ID = "fixture-run"
LOADED_AT = dt.datetime(2026, 12, 9, 6, 30, tzinfo=dt.timezone.utc)


def item_key(src: str, suffix: str) -> str:
    return f"{src}|{suffix}"


def _q(v: float | int | str) -> Decimal:
    return Decimal(str(v)).quantize(Decimal("0.0001"))


def _usd(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"))


def dims() -> dict[str, list[dict]]:
    ref_source_system, dim_erp_source, dim_item, dim_customer = [], [], [], []
    for i, src in enumerate(SOURCES, start=1):
        name, platform, release, region, _org, qd = META[src]
        ref_source_system.append({"source_system": src, "source_name": name, "platform": platform, "release": release,
                                  "region": region, "qty_decimals": qd, "cost_decimals": 4 if platform == "JDE_E1" else 0,
                                  "max_carry_forward_days": 3, "sort_order": i})
        dim_erp_source.append({"source_system": src, "source_name": name, "platform": platform, "release": release,
                               "region": region, "org_count": 1,
                               "latest_extract_date": D1 if src == "JDE_AMER" else LATEST, "sort_order": i})
        for suffix, (num, desc, cat, fran, uom, lot, _cost, gid) in ITEMS.items():
            attr = {"JDE_E1": "IMGLPT", "ORACLE_EBS": "item_type", "SAP_S4": "MTART"}[platform]
            val = {"FG": {"JDE_E1": "FG01", "ORACLE_EBS": "FG", "SAP_S4": "FERT"},
                   "RM": {"JDE_E1": "RM01", "ORACLE_EBS": "P", "SAP_S4": "ROH"},
                   "WIP": {"JDE_E1": "WP01", "ORACLE_EBS": "SA", "SAP_S4": "HALB"}}[cat][platform]
            global_id = gid or (f"GI-1100{i}" if suffix == "I2" and src not in ("JDE_APAC", "SAP_S4") else
                                "GI-10002" if suffix == "I2" else None)
            dim_item.append({"item_key": item_key(src, suffix), "source_system": src, "source_item_id": suffix,
                             "item_number": f"{num}-{src[:3]}", "item_description": desc, "inventory_category": cat,
                             "source_category_attribute": attr, "source_category_value": val, "franchise": fran,
                             "uom": uom, "is_lot_controlled": lot, "global_item_id": global_id})
        dim_customer.append({"customer_key": f"{src}|INTERNAL", "source_system": src, "source_customer_id": None,
                             "customer_name": "Company-held (internal)", "city": None, "country": None,
                             "customer_type": "INTERNAL", "global_customer_id": None, "global_customer_name": None})
        northlake = src in ("ORA_AMER", "JDE_AMER", "SAP_S4")
        dim_customer.append({"customer_key": f"{src}|C1", "source_system": src, "source_customer_id": "C1",
                             "customer_name": "Northlake Health System" if northlake else f"St. Aurelia Hospital {src}",
                             "city": "Northlake" if northlake else "Aurelia", "country": "US" if northlake else "DE",
                             "customer_type": "HOSPITAL",
                             "global_customer_id": NORTHLAKE if northlake else f"GC-001{i:02d}",
                             "global_customer_name": "Northlake Health System" if northlake else f"St. Aurelia Hospital {src}"})
        dim_customer.append({"customer_key": f"{src}|C2", "source_system": src, "source_customer_id": "C2",
                             "customer_name": f"Riverbend Surgery Center {i}", "city": "Riverbend", "country": "US",
                             "customer_type": "ASC", "global_customer_id": f"GC-002{i:02d}",
                             "global_customer_name": f"Riverbend Surgery Center {i}"})
    dim_customer.append({"customer_key": "ORA_AMER|UNRESOLVED", "source_system": "ORA_AMER", "source_customer_id": None,
                         "customer_name": "Unresolved consignment location", "city": None, "country": None,
                         "customer_type": "UNRESOLVED", "global_customer_id": None, "global_customer_name": None})
    dim_stock_status = [{"stock_status": c, "precedence": p, "label": lbl, "fact_column": col} for c, p, col, lbl in STATUSES]
    ref_nettable_rule = [{"rule_version": 1, "source_system": src, "holding_type": h, "stock_status": st[0],
                          "is_nettable": st[0] == "AVAILABLE", "rationale": "default: only unrestricted stock is nettable",
                          "approved_by": SETUP_USER, "approved_at": LOADED_AT, "effective_from": dt.date(2026, 9, 11)}
                         for src in SOURCES for h in ("CUSTOMER_CONSIGNMENT", "INTERNAL") for st in STATUSES]
    ref_item_category_map = [
        {"source_system": "JDE_APAC", "source_attribute": "IMGLPT", "source_value": "FG01", "inventory_category": "FG",
         "description": "Finished goods"},
        {"source_system": "SAP_S4", "source_attribute": "MTART", "source_value": "ZIMP", "inventory_category": "FG",
         "description": "Custom implant material type"},
        {"source_system": "ORA_AMER", "source_attribute": "item_type", "source_value": "P", "inventory_category": "RM",
         "description": "Purchased raw material"}]
    ref_source_status_map = [
        {"source_system": "JDE_APAC", "code_type": "JDE_LOT_STATUS", "source_code": "Q", "stock_status": "QUALITY_INSPECTION",
         "description": "Quality inspection"},
        {"source_system": "ORA_INTL", "code_type": "ORA_MATERIAL_STATUS", "source_code": "Quarantine",
         "stock_status": "BLOCKED", "description": "Quarantine"},
        {"source_system": "SAP_S4", "code_type": "SAP_STOCK_COLUMN", "source_code": "INSME",
         "stock_status": "QUALITY_INSPECTION", "description": "Stock in quality inspection"}]
    return {"ref_source_system": ref_source_system, "dim_erp_source": dim_erp_source, "dim_item": dim_item,
            "dim_customer": dim_customer, "dim_stock_status": dim_stock_status, "ref_nettable_rule": ref_nettable_rule,
            "ref_item_category_map": ref_item_category_map, "ref_source_status_map": ref_source_status_map}


def _positions_for(d: dt.date, k: int) -> list[dict]:
    """Atomic positions of one date (k = day index; JDE_AMER is carried forward on D2 from D1)."""
    out: list[dict] = []
    for si, src in enumerate(SOURCES):
        _name, platform, _rel, _reg, org, _qd = META[src]
        kk = 0 if (src == "JDE_AMER" and d == D2) else k
        eff = D1 if (src == "JDE_AMER" and d == D2) else d
        cf = src == "JDE_AMER" and d == D2

        def pos(suffix: str, cust: str, holding: str, status: str, qty: Any, lot: str, expiry: dt.date | None,
                category: str | None = None, loc: str = "MAIN") -> None:
            num, _desc, cat, _f, uom, _lot, cost, _g = ITEMS[suffix]
            q = _q(qty)
            pid = hashlib.sha256(f"{src}|{org}|{loc}|{suffix}|{lot}|{status}|{cust}|{category or cat}".encode()).hexdigest()[:32]
            out.append({"snapshot_date": d, "position_id": pid, "source_system": src, "platform": platform,
                        "org_code": org, "location_code": loc, "source_item_id": suffix, "item_key": item_key(src, suffix),
                        "lot_number": lot, "lot_expiry_date": expiry, "holding_type": holding,
                        "source_customer_id": None if holding == "INTERNAL" else cust.split("|")[1],
                        "customer_key": cust, "inventory_category": category or cat, "stock_status": status,
                        "source_status_code": {"AVAILABLE": "", "QUALITY_INSPECTION": "Q"}.get(status, status[:3]),
                        "qty": q, "uom": uom, "unit_cost_local": cost.quantize(Decimal("0.000001")), "currency_code": "USD",
                        "fx_rate_to_usd": Decimal("1.00000000"), "value_usd": _usd(q * cost),
                        "effective_extract_date": eff, "is_carried_forward": cf})

        internal = f"{src}|INTERNAL"
        pos("I1", internal, "INTERNAL", "AVAILABLE", 100 + 10 * si + kk, "L1", LATEST + dt.timedelta(days=20))
        pos("I1", internal, "INTERNAL", "QUALITY_INSPECTION", 5 + si, "L2", LATEST + dt.timedelta(days=400))
        pos("I1", internal, "INTERNAL", "EXPIRED", 2, "L0", d - dt.timedelta(days=3))
        pos("I1", internal, "INTERNAL", "WIP_IN_PROCESS", 12 + si, "", None, category="WIP", loc="WIP")
        pos("I2", internal, "INTERNAL", "AVAILABLE", 40 + si, "", None)
        pos("I2", internal, "INTERNAL", "BLOCKED", 3, "", None, loc="MRB")
        pos("I3", internal, "INTERNAL", "AVAILABLE", Decimal("1500.5") + 10 * si, "R1", LATEST + dt.timedelta(days=700))
        pos("I3", internal, "INTERNAL", "QUALITY_INSPECTION", Decimal("200.25"), "R2", LATEST + dt.timedelta(days=700))
        if src == "SAP_S4":
            pos("I3", internal, "INTERNAL", "NON_NETTABLE_LOCATION", 50, "R3", LATEST + dt.timedelta(days=700), loc="RT01")
        if src == "JDE_AMER":
            pos("I2", internal, "INTERNAL", "AVAILABLE", -3, "", None, loc="BACKFLUSH")
        pos("I4", internal, "INTERNAL", "WIP_IN_PROCESS", 30 + si, "", None, loc="WIP")
        pos("I1", f"{src}|C1", "CUSTOMER_CONSIGNMENT", "AVAILABLE", 6 + kk, "L1", LATEST + dt.timedelta(days=20), loc="CSG1")
        if src == "ORA_AMER":
            pos("I1", f"{src}|C1", "CUSTOMER_CONSIGNMENT", "EXPIRED", 1, "L0", d - dt.timedelta(days=1), loc="CSG1")
            pos("I1", "ORA_AMER|UNRESOLVED", "CUSTOMER_CONSIGNMENT", "AVAILABLE", 2, "L1", LATEST + dt.timedelta(days=20),
                loc="CSG9")
        pos("I2", f"{src}|C2", "CUSTOMER_CONSIGNMENT", "AVAILABLE", 4, "", None, loc="CSG2")
        if platform == "ORACLE_EBS":
            pos("I2", f"{src}|C2", "CUSTOMER_CONSIGNMENT", "HOLD", 1, "", None, loc="CSG2")
    return out


def _nettable(rules: dict, src: str, holding: str, status: str) -> bool:
    return rules[(src, holding, status)]


def build() -> dict[str, list[dict]]:
    t = dims()
    rules = {(r["source_system"], r["holding_type"], r["stock_status"]): r["is_nettable"] for r in t["ref_nettable_rule"]}
    glob_item = {r["item_key"]: r["global_item_id"] for r in t["dim_item"]}
    glob_cust = {r["customer_key"]: r["global_customer_id"] for r in t["dim_customer"]}
    positions: dict[dt.date, list[dict]] = {d: _positions_for(d, k) for k, d in enumerate(DATES)}
    fact: list[dict] = []
    for d, rows in positions.items():
        groups: dict[tuple, list[dict]] = {}
        for p in rows:
            groups.setdefault((p["source_system"], p["customer_key"], p["item_key"], p["inventory_category"]), []).append(p)
        for (src, cust, item, cat), ps in sorted(groups.items()):
            holding = ps[0]["holding_type"]
            row: dict[str, Any] = {"snapshot_date": d, "source_system": src, "customer_key": cust, "item_key": item,
                                   "inventory_category": cat, "holding_type": holding,
                                   "global_customer_id": glob_cust.get(cust), "global_item_id": glob_item.get(item),
                                   "uom": ps[0]["uom"]}
            for col in STATUS_COL.values():
                row[col] = _q(0)
            on_hand = net = exp30 = Decimal(0)
            v_on = v_net = Decimal(0)
            for p in ps:
                row[STATUS_COL[p["stock_status"]]] += p["qty"]
                on_hand += p["qty"]
                v_on += p["value_usd"]
                if _nettable(rules, src, holding, p["stock_status"]):
                    net += p["qty"]
                    v_net += p["value_usd"]
                    e = p["lot_expiry_date"]
                    if e is not None and d < e <= d + dt.timedelta(days=30):
                        exp30 += p["qty"]
            row.update({"on_hand_qty": _q(on_hand), "nettable_qty": _q(net), "non_nettable_qty": _q(on_hand - net),
                        "expiring_30d_qty": _q(exp30), "on_hand_value_usd": _usd(v_on), "nettable_value_usd": _usd(v_net),
                        "non_nettable_value_usd": _usd(v_on - v_net),
                        "lot_count": len({p["lot_number"] for p in ps if p["lot_number"]}), "position_count": len(ps),
                        "rule_version": 1, "effective_extract_date": ps[0]["effective_extract_date"],
                        "is_carried_forward": ps[0]["is_carried_forward"], "run_id": RUN_ID, "_loaded_at": LOADED_AT})
            fact.append(row)
    agg_groups: dict[tuple, list[dict]] = {}
    for f in fact:
        agg_groups.setdefault((f["snapshot_date"], f["source_system"], f["inventory_category"], f["holding_type"]), []).append(f)
    measures = ["on_hand_qty", "nettable_qty", "non_nettable_qty", *STATUS_COL.values(), "expiring_30d_qty",
                "on_hand_value_usd", "nettable_value_usd", "non_nettable_value_usd"]
    agg = []
    for (d, src, cat, hold), fs in sorted(agg_groups.items()):
        row = {"snapshot_date": d, "source_system": src, "inventory_category": cat, "holding_type": hold,
               "row_count": len(fs), "customer_count": len({f["customer_key"] for f in fs}),
               "item_count": len({f["item_key"] for f in fs}),
               "is_carried_forward": any(f["is_carried_forward"] for f in fs)}
        for m in measures:
            row[m] = sum((f[m] for f in fs), Decimal(0))
        agg.append(row)
    audit, dq = [], []
    for d in DATES:
        for src in SOURCES:
            fs = [f for f in fact if f["snapshot_date"] == d and f["source_system"] == src]
            cf = src == "JDE_AMER" and d == D2
            audit.append({"snapshot_date": d, "source_system": src, "effective_extract_date": D1 if cf else d,
                          "status": "CARRIED_FORWARD" if cf else "OK", "bronze_rows": 40 + len(fs),
                          "position_rows": sum(f["position_count"] for f in fs), "fact_rows": len(fs),
                          "on_hand_qty": sum((f["on_hand_qty"] for f in fs), Decimal(0)),
                          "nettable_qty": sum((f["nettable_qty"] for f in fs), Decimal(0)),
                          "on_hand_value_usd": sum((f["on_hand_value_usd"] for f in fs), Decimal(0)),
                          "rule_version": 1, "run_id": RUN_ID, "loaded_at": LOADED_AT})
            checks = [("extract_completeness", "FAIL", "WARN" if cf else "PASS"),
                      ("bronze_fact_reconciliation", "FAIL", "PASS")]
            if src == "JDE_AMER":
                checks.append(("negative_on_hand", "WARN", "WARN"))
            if src == "ORA_AMER":
                checks.append(("unresolved_customer", "WARN", "WARN"))
            if src == "JDE_EMEA" and d == LATEST:
                checks.append(("unmapped_category", "FAIL", "FAIL"))
            for name, sev, status in checks:
                dq.append({"snapshot_date": d, "source_system": src, "check_name": name, "severity": sev,
                           "status": status, "observed_value": _q(1 if status != "PASS" else 0),
                           "expected_value": _q(0), "detail": f"{name} for {src} on {d}", "run_id": RUN_ID})
    t.update({"fact_inventory_snapshot_daily": fact, "agg_inventory_daily": agg,
              "inv_position_latest": positions[LATEST], "snapshot_load_audit": audit, "dq_check_result": dq})
    return t


APP_SETTINGS = [{"key": "setup_job_id", "value": "111"}, {"key": "daily_job_id", "value": "222"},
                {"key": "metric_view", "value": "test_catalog.erp_inv_gold.mv_inventory_snapshot"},
                {"key": "lakebase_project", "value": "erpinv-test"},
                {"key": "lakebase_endpoint_host", "value": "ep-test.database.example.com"},
                {"key": "history_start", "value": "2026-09-11"}, {"key": "history_end", "value": "2026-12-09"}]


# ---------------------------------------------------------------------------------------------- shipped snapshot

def _json(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, dt.datetime):
        return v.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(v, dt.date):
        return v.isoformat()
    return v


SNAPSHOT_TABLES = ("fact_inventory_snapshot_daily", "agg_inventory_daily", "inv_position_latest", "snapshot_load_audit",
                   "dq_check_result", "dim_item", "dim_customer", "dim_erp_source", "dim_stock_status",
                   "ref_nettable_rule", "ref_item_category_map", "ref_source_status_map", "ref_source_system")


def write_snapshot(directory: Path, data: dict[str, list[dict]], columns_of: dict[str, list[str]]) -> Path:
    """The shipped-snapshot format (contracts/api.md): fact = latest date only, everything else as built."""
    directory.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name in SNAPSHOT_TABLES:
        rows = data[name]
        if name == "fact_inventory_snapshot_daily":
            rows = [r for r in rows if r["snapshot_date"] == LATEST]
        cols = columns_of[name]
        doc = {"table": name, "columns": cols, "rows": [[_json(r.get(c)) for c in cols] for r in rows]}
        with gzip.open(directory / f"{name}.json.gz", "wt", encoding="utf-8") as fh:
            json.dump(doc, fh)
        counts[name] = len(rows)
    (directory / "manifest.json").write_text(json.dumps({"exported_at": "2026-12-09T07:00:00Z", "latest_date": LATEST.isoformat(),
                                                         "catalog": "test_catalog", "tables": counts}), encoding="utf-8")
    return directory


# ---------------------------------------------------------------------------------------------- PostgreSQL / SQLite

_PG = {"STRING": "text", "DATE": "date", "TIMESTAMP": "timestamptz", "BOOLEAN": "boolean", "INT": "integer",
       "BIGINT": "bigint", "DOUBLE": "double precision"}


def pg_type(t: str) -> str:
    if t.upper().startswith("DECIMAL"):
        return "numeric" + t[len("DECIMAL"):]
    return _PG[t.upper()]


def pg_load_serving(conn, schema: str, specs: dict, data: dict[str, list[dict]]) -> None:
    """Create ``schema`` with every ``serve: true`` table (types + PK like a Lakebase synced table) and load rows."""
    from psycopg import sql

    conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    for name, spec in specs.items():
        if not spec.serve:
            continue
        cols = sql.SQL(", ").join(sql.SQL("{} {}").format(sql.Identifier(c), sql.SQL(pg_type(spec.raw_types[c])))
                                  for c in spec.columns)
        pk = sql.SQL(", ").join(sql.Identifier(c) for c in spec.pk)
        conn.execute(sql.SQL("CREATE TABLE {}.{} ({}, PRIMARY KEY ({}))").format(
            sql.Identifier(schema), sql.Identifier(name), cols, pk))
        rows = data.get(name) or []
        if rows:
            names = list(spec.columns)
            with conn.cursor() as cur:
                cur.executemany(sql.SQL("INSERT INTO {}.{} ({}) VALUES ({})").format(
                    sql.Identifier(schema), sql.Identifier(name), sql.SQL(", ").join(sql.Identifier(c) for c in names),
                    sql.SQL(", ").join(sql.Placeholder() for _ in names)), [[r.get(c) for c in names] for r in rows])


def pg_create_app_schema(conn, schema: str, ddl: str) -> None:
    """Apply model/lakebase_app.sql (as the setup job does) — every statement, ``{schema}`` replaced."""
    from psycopg import sql

    conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
    text = "\n".join(line for line in ddl.replace("{schema}", f'"{schema}"').splitlines()
                     if not line.strip().startswith("--"))
    for stmt in (s.strip() for s in text.split(";")):
        if stmt:
            conn.execute(stmt)


def pg_seed_app(conn, schema: str, data: dict[str, list[dict]]) -> None:
    """Reset + seed the app tables like the setup job: rule version 1 = the defaults in ref_nettable_rule."""
    from psycopg import sql

    conn.execute(sql.SQL("TRUNCATE {}, {}, {}, {}, {} RESTART IDENTITY").format(
        *(sql.Identifier(schema, t) for t in ("nettable_rule", "rule_version", "rule_change_request", "app_admin",
                                              "audit_event"))))
    with conn.cursor() as cur:
        cur.executemany(sql.SQL("INSERT INTO {} (source_system, holding_type, stock_status, is_nettable, rationale, "
                                "rule_version, updated_by, updated_at) VALUES (%s, %s, %s, %s, %s, 1, %s, %s)")
                        .format(sql.Identifier(schema, "nettable_rule")),
                        [(r["source_system"], r["holding_type"], r["stock_status"], r["is_nettable"], r["rationale"],
                          SETUP_USER, LOADED_AT) for r in data["ref_nettable_rule"]])
    conn.execute(sql.SQL("INSERT INTO {} (rule_version, approved_by, approved_at, request_id, summary) "
                         "VALUES (1, %s, %s, NULL, 'seeded defaults: only AVAILABLE is nettable')")
                 .format(sql.Identifier(schema, "rule_version")), (SETUP_USER, LOADED_AT))


def sqlite_load(db, specs: dict, data: dict[str, list[dict]]) -> None:
    """The fake warehouse's tables (every UC gold/silver table of the contract + app_settings), all dates."""
    for name, spec in specs.items():
        cols = ", ".join(f'"{c}"' for c in spec.columns)
        db.execute(f'CREATE TABLE "{name}" ({cols})')
        rows = data.get(name) or (APP_SETTINGS if name == "app_settings" else [])
        if rows:
            names = list(spec.columns)

            def conv(v: Any) -> Any:
                if isinstance(v, bool):
                    return int(v)
                if isinstance(v, Decimal):
                    return float(v)
                if isinstance(v, (dt.date, dt.datetime)):
                    return _json(v)
                return v

            db.executemany(f'INSERT INTO "{name}" ({cols}) VALUES ({", ".join("?" for _ in names)})',
                           [[conv(r.get(c)) for c in names] for r in rows])
    db.commit()

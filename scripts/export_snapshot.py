"""Export the shipped snapshot — the app's third read tier — from UC gold via the SQL warehouse.

    python scripts/export_snapshot.py -p DEFAULT [--catalog main] [--warehouse-id <warehouse-id>] \
        [--out app/backend/data/snapshot]

Format (contracts/api.md "Shipped snapshot"):
  manifest.json      {"exported_at", "latest_date", "catalog", "tables": {name: row count}}
  <name>.json.gz     gzip of {"table", "columns": [...], "rows": [[...]]}; dates ISO strings, decimals JSON numbers,
                     booleans JSON booleans; columns in contract order (model/warehouse.yml); rows sorted by the
                     primary key; gzip mtime 0 (re-exporting unchanged data gives identical files).
Tables: fact (latest date), agg_inventory_daily (all), inv_position_latest, snapshot_load_audit (all),
dq_check_result (latest 14 dates), dim_item, dim_customer, dim_erp_source, dim_stock_status, ref_nettable_rule (all
versions), ref_item_category_map, ref_source_status_map, ref_source_system. Fails if the total exceeds 15 MB.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import io
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.pipeline import ddl  # noqa: E402
from src.pipeline.engine import WarehouseEngine  # noqa: E402

MAX_BYTES = 15 * 1024 * 1024
# table → (layer schema key, WHERE clause)
TABLES = {
    "fact_inventory_snapshot_daily": ("gold", "snapshot_date = (SELECT max(snapshot_date) FROM {fq})"),
    "agg_inventory_daily": ("gold", None),
    "inv_position_latest": ("gold", None),
    "snapshot_load_audit": ("gold", None),
    "dq_check_result": ("gold", "snapshot_date IN (SELECT DISTINCT snapshot_date FROM {fq} "
                                "ORDER BY snapshot_date DESC LIMIT 14)"),
    "dim_item": ("gold", None),
    "dim_customer": ("gold", None),
    "dim_erp_source": ("gold", None),
    "dim_stock_status": ("gold", None),
    "ref_nettable_rule": ("gold", None),
    "ref_item_category_map": ("gold", None),
    "ref_source_status_map": ("gold", None),
    "ref_source_system": ("gold", None),
}


def to_json_value(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() and v.as_tuple().exponent >= 0 else float(v)
    if isinstance(v, float):
        return v
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return str(v)


def gz_bytes(payload: dict) -> bytes:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, compresslevel=9) as fh:
        fh.write(raw)
    return buf.getvalue()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-p", "--profile", default="DEFAULT")
    ap.add_argument("--catalog", default="main")
    ap.add_argument("--gold-schema", default="erp_inv_gold")
    ap.add_argument("--warehouse-id", default="<warehouse-id>")
    ap.add_argument("--out", default=str(ROOT / "app" / "backend" / "data" / "snapshot"))
    args = ap.parse_args(argv)
    from databricks.sdk import WorkspaceClient

    eng = WarehouseEngine(WorkspaceClient(profile=args.profile), args.warehouse_id)
    model = ddl.warehouse_model(ROOT)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    fq_fact = ddl.fq(args.catalog, args.gold_schema, "fact_inventory_snapshot_daily")
    latest = eng.execute(f"SELECT CAST(max(snapshot_date) AS STRING) AS d FROM {fq_fact}")[0]["d"]
    if not latest:
        raise RuntimeError(f"{fq_fact} is empty — run the setup job first")
    counts: dict[str, int] = {}
    sizes: dict[str, int] = {}
    for name, (layer, where) in TABLES.items():
        fq = ddl.fq(args.catalog, args.gold_schema, name)
        cols = [c["name"] for c in ddl.table_columns(model, name)]
        pk = model["tables"][name].get("primary_key") or cols[:1]
        sql = f"SELECT {', '.join(ddl.q(c) for c in cols)} FROM {fq}"
        if where:
            sql += " WHERE " + where.format(fq=fq)
        sql += " ORDER BY " + ", ".join(ddl.q(c) for c in pk)
        rows = eng.execute(sql)
        data = [[to_json_value(r[c]) for c in cols] for r in rows]
        blob = gz_bytes({"table": name, "columns": cols, "rows": data})
        (out / f"{name}.json.gz").write_bytes(blob)
        counts[name] = len(data)
        sizes[name] = len(blob)
        print(f"[export] {name:32s} {len(data):7d} rows {len(blob) / 1024:9.1f} KiB", flush=True)
    total = sum(sizes.values())
    manifest = {"exported_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
                "latest_date": latest, "catalog": args.catalog, "tables": counts}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"[export] total {total / 1024 / 1024:.2f} MB compressed (limit 15 MB) → {out}", flush=True)
    if total > MAX_BYTES:
        raise RuntimeError(f"shipped snapshot is {total} bytes, over the 15 MB limit")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()

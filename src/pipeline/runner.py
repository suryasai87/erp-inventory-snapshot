"""Run the conformance + snapshot SQL (src/pipeline/sql/) for a window of snapshot dates.

Statements are rendered from the files in order: ``{{include file}}`` pulls shared CTEs / per-family queries in,
``${bronze}`` / ``${silver}`` / ``${gold}`` become fully-qualified schemas, ``${n_tables_<PLATFORM>}`` the number of
bronze tables a complete extract of that platform has (model/sources.yml). Dates and the run id are bound as named
parameters (``:start``, ``:end``, ``:run_id``). Window statements run in chunks of ``chunk_days``; each uses
``REPLACE WHERE snapshot_date BETWEEN :start AND :end`` so any rebuild of any range is idempotent.
"""
from __future__ import annotations

import datetime as dt
import re
import time
from pathlib import Path
from typing import Callable

SQL_DIR = Path(__file__).resolve().parent / "sql"

# (file, windowed?) — windowed statements take :start/:end; the others rebuild a current view once per run.
STEPS: list[tuple[str, bool]] = [
    ("10_silver_inv_position_daily.sql", True),
    ("11_silver_dim_org.sql", False),
    ("20_gold_dim_item.sql", False),
    ("21_gold_dim_customer.sql", False),
    ("22_gold_dim_erp_source.sql", False),
    ("30_gold_fact_inventory_snapshot_daily.sql", True),
    ("31_gold_agg_inventory_daily.sql", True),
    ("32_gold_inv_position_latest.sql", False),
    ("40_gold_snapshot_load_audit.sql", True),
    ("41_gold_dq_check_result.sql", True),
]
TARGET = {
    "10_silver_inv_position_daily.sql": ("silver", "inv_position_daily"),
    "11_silver_dim_org.sql": ("silver", "dim_org"),
    "20_gold_dim_item.sql": ("gold", "dim_item"),
    "21_gold_dim_customer.sql": ("gold", "dim_customer"),
    "22_gold_dim_erp_source.sql": ("gold", "dim_erp_source"),
    "30_gold_fact_inventory_snapshot_daily.sql": ("gold", "fact_inventory_snapshot_daily"),
    "31_gold_agg_inventory_daily.sql": ("gold", "agg_inventory_daily"),
    "32_gold_inv_position_latest.sql": ("gold", "inv_position_latest"),
    "40_gold_snapshot_load_audit.sql": ("gold", "snapshot_load_audit"),
    "41_gold_dq_check_result.sql": ("gold", "dq_check_result"),
}
INCLUDE = re.compile(r"\{\{include\s+([A-Za-z0-9_.]+)\}\}")
PLACEHOLDER = re.compile(r"\$\{([a-zA-Z0-9_]+)\}")
# DQ checks whose FAIL means the pipeline itself is wrong (the build fails); MISSING extracts and unmapped
# categories are source-data findings that are reported, not raised.
INTEGRITY_CHECKS = ("bronze_fact_reconciliation", "wip_reconciliation", "duplicate_grain", "status_sum")


def read_sql(name: str, sql_dir: Path = SQL_DIR, depth: int = 0) -> str:
    if depth > 4:
        raise RecursionError(f"include nesting too deep at {name}")
    text = (sql_dir / name).read_text(encoding="utf-8")
    return INCLUDE.sub(lambda m: read_sql(m.group(1), sql_dir, depth + 1).strip(), text)


def substitutions(catalog: str, schemas: dict[str, str], root: Path) -> dict[str, str]:
    from .ddl import q, sources_model

    src = sources_model(root)
    counts: dict[str, int] = {}
    for _name, t in src["tables"].items():
        if t["family"] != "ALL":
            counts[t["family"]] = counts.get(t["family"], 0) + 1
    subs = {k: f"{q(catalog)}.{q(v)}" for k, v in schemas.items()}
    subs.update({f"n_tables_{fam}": str(n) for fam, n in counts.items()})
    return subs


def render(name: str, subs: dict[str, str], sql_dir: Path = SQL_DIR) -> str:
    text = read_sql(name, sql_dir)
    out = PLACEHOLDER.sub(lambda m: subs[m.group(1)] if m.group(1) in subs else m.group(0), text)
    left = sorted(set(PLACEHOLDER.findall(out)))
    if left:
        raise ValueError(f"{name}: unresolved placeholders {left}")
    return out


def chunks(start: dt.date, end: dt.date, days: int) -> list[tuple[dt.date, dt.date]]:
    out = []
    a = start
    while a <= end:
        b = min(end, a + dt.timedelta(days=days - 1))
        out.append((a, b))
        a = b + dt.timedelta(days=1)
    return out


def bind(sql: str, params: dict) -> dict | None:
    """Only the named parameters the statement references (``:name`` not followed by an identifier char)."""
    used = {k: v for k, v in params.items() if re.search(rf":{k}(?![A-Za-z0-9_])", sql)}
    return used or None


def build(engine, catalog: str, schemas: dict[str, str], start: dt.date, end: dt.date, run_id: str, root: Path,
          chunk_days: int = 31, log: Callable[[str], None] = print) -> list[dict]:
    """Run every step for [start, end]; returns per-step timings."""
    if end < start:
        raise ValueError(f"end {end} is before start {start}")
    subs = substitutions(catalog, schemas, root)
    report = []
    for name, windowed in STEPS:
        sql = render(name, subs)
        t0 = time.monotonic()
        if windowed:
            for a, b in chunks(start, end, chunk_days):
                engine.execute(sql, bind(sql, {"start": a, "end": b, "run_id": run_id}))
        else:
            engine.execute(sql, bind(sql, {"run_id": run_id}))
        secs = time.monotonic() - t0
        layer, table = TARGET[name]
        report.append({"step": name, "table": f"{schemas[layer]}.{table}", "seconds": round(secs, 1)})
        log(f"{name:45s} {secs:7.1f}s")
    return report

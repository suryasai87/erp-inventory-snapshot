"""Setup / daily task: conform bronze → silver, snapshot silver → gold, DQ — for a window or one date.

    python src/setup/build_snapshot.py --catalog <catalog> --start 2026-09-11 --end 2026-12-09 --run-id <id> \
        [--profile DEFAULT --warehouse-id <id>]
    python src/setup/build_snapshot.py --catalog <catalog> --snapshot-date 2026-12-10 --run-id <id>

Runs src/pipeline/sql/* in order (silver positions per platform family then UNION, dim_org, gold dims, fact, daily
aggregate, latest positions, load audit, nine DQ checks). Every windowed write is
``INSERT INTO … REPLACE WHERE snapshot_date BETWEEN :start AND :end`` — rebuilding any range is idempotent.
Prints row counts and the DQ summary; raises when an integrity check (reconciliation, WIP reconciliation,
duplicate grain, status sum) FAILs. Skipping the landing (daily job ``skip_landing=true``) is a job-level condition.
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
import uuid  # noqa: E402

from src.setup import common as cm  # noqa: E402
from src.pipeline import ddl, runner  # noqa: E402
from src.pipeline.engine import make_engine  # noqa: E402


def resolve_window(args) -> tuple[dt.date, dt.date]:
    start, end = cm.parse_date(args.start), cm.parse_date(args.end)
    if start or end:
        if not (start and end):
            raise ValueError("--start and --end go together")
        return start, end
    d = cm.resolve_snapshot_date(args.snapshot_date, args.run_date)
    return d, d


def summary(eng, cat: str, sch: dict[str, str], start: dt.date, end: dt.date) -> list[str]:
    p = {"start": start, "end": end}
    g, s = sch["gold"], sch["silver"]
    counts = eng.execute(
        f"SELECT 'silver.inv_position_daily' AS t, count(*) AS n FROM {ddl.fq(cat, s, 'inv_position_daily')} "
        "WHERE snapshot_date BETWEEN :start AND :end UNION ALL "
        f"SELECT 'gold.fact_inventory_snapshot_daily', count(*) FROM {ddl.fq(cat, g, 'fact_inventory_snapshot_daily')} "
        "WHERE snapshot_date BETWEEN :start AND :end UNION ALL "
        f"SELECT 'gold.agg_inventory_daily', count(*) FROM {ddl.fq(cat, g, 'agg_inventory_daily')} "
        "WHERE snapshot_date BETWEEN :start AND :end UNION ALL "
        f"SELECT 'gold.snapshot_load_audit', count(*) FROM {ddl.fq(cat, g, 'snapshot_load_audit')} "
        "WHERE snapshot_date BETWEEN :start AND :end UNION ALL "
        f"SELECT 'gold.dq_check_result', count(*) FROM {ddl.fq(cat, g, 'dq_check_result')} "
        "WHERE snapshot_date BETWEEN :start AND :end UNION ALL "
        f"SELECT 'gold.inv_position_latest', count(*) FROM {ddl.fq(cat, g, 'inv_position_latest')} UNION ALL "
        f"SELECT 'gold.dim_item', count(*) FROM {ddl.fq(cat, g, 'dim_item')} UNION ALL "
        f"SELECT 'gold.dim_customer', count(*) FROM {ddl.fq(cat, g, 'dim_customer')} UNION ALL "
        f"SELECT 'silver.dim_org', count(*) FROM {ddl.fq(cat, s, 'dim_org')}", p)
    cm.print_table(["table", f"rows ({start}..{end} for windowed tables)"], [[r["t"], r["n"]] for r in counts],
                   title="build row counts")
    audit = eng.execute(
        f"SELECT status, count(*) AS n FROM {ddl.fq(cat, g, 'snapshot_load_audit')} "
        "WHERE snapshot_date BETWEEN :start AND :end GROUP BY status ORDER BY status", p)
    cm.print_table(["audit status", "source-days"], [[r["status"], r["n"]] for r in audit], title="snapshot_load_audit")
    dq = eng.execute(
        f"SELECT check_name, severity, count_if(status = 'PASS') AS pass, count_if(status = 'WARN') AS warn, "
        f"count_if(status = 'FAIL') AS fail FROM {ddl.fq(cat, g, 'dq_check_result')} "
        "WHERE snapshot_date BETWEEN :start AND :end GROUP BY check_name, severity ORDER BY check_name", p)
    cm.print_table(["check", "severity", "pass", "warn", "fail"],
                   [[r["check_name"], r["severity"], r["pass"], r["warn"], r["fail"]] for r in dq],
                   title="dq_check_result (source-days)")
    bad = eng.execute(
        f"SELECT snapshot_date, source_system, check_name, detail FROM {ddl.fq(cat, g, 'dq_check_result')} "
        "WHERE snapshot_date BETWEEN :start AND :end AND status = 'FAIL' "
        f"AND check_name IN ({', '.join(cm.sql_lit(c) for c in runner.INTEGRITY_CHECKS)}) "
        "ORDER BY snapshot_date, source_system, check_name LIMIT 50", p)
    return [f"{r['snapshot_date']} {r['source_system']} {r['check_name']}: {r['detail']}" for r in bad]


def main(argv: list[str] | None = None) -> None:
    ap = cm.parser(__doc__.splitlines()[0])
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--snapshot-date", default=None)
    ap.add_argument("--run-date", default=None)
    ap.add_argument("--run-id", default=None, help="job run id ({{job.run_id}}); a uuid when run by hand")
    ap.add_argument("--chunk-days", type=int, default=31)
    args = cm.parse(ap, argv)
    start, end = resolve_window(args)
    run_id = str(args.run_id or f"manual-{uuid.uuid4().hex[:12]}")
    eng = make_engine(args.profile, args.warehouse_id)
    sch = cm.schemas(args)
    cm.log("build", f"window {start}..{end} run_id={run_id} engine={eng.name}")
    report = runner.build(eng, args.catalog, sch, start, end, run_id, args.root, chunk_days=args.chunk_days,
                          log=lambda m: cm.log("build", m))
    cm.print_table(["step", "target", "seconds"], [[r["step"], r["table"], r["seconds"]] for r in report],
                   title="pipeline steps")
    bad = summary(eng, args.catalog, sch, start, end)
    if bad:
        raise RuntimeError(f"{len(bad)} integrity DQ check(s) FAILED:\n  " + "\n  ".join(bad))
    cm.log("ok", f"snapshot {start}..{end} built; integrity checks pass")


if __name__ == "__main__":
    main()

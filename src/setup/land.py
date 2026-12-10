"""Setup / daily task: land the deterministic ERP extracts in bronze (demo stand-in for Lakeflow Connect).

    python src/setup/land.py --catalog <catalog> --mode history --start 2026-09-11 --end 2026-12-09 \
        [--profile DEFAULT --warehouse-id <id>]
    python src/setup/land.py --catalog <catalog> --mode daily --snapshot-date 2026-12-10

history  every extract of [start, end]            daily  the extract of one date (simulated from SIM_START)
For each bronze table the window's rows are written to one parquet file in the staging volume
erp_inv_bronze.landing (DECIMAL / TIMESTAMP as exact text), then
``INSERT INTO <table> REPLACE WHERE _extract_date BETWEEN :start AND :end SELECT CAST(...) FROM parquet.`…```
(extract_manifest on extract_date) — re-landing a window is idempotent; a planted missing extract (story S1) has
no rows and no manifest entry. The day's FX rates land in gold.ref_fx_rate_daily the same way.
Inside the job the volume is written through /Volumes; from a laptop the files are uploaded with the Files API.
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
import shutil  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import uuid  # noqa: E402
from pathlib import Path  # noqa: E402

from src.setup import common as cm  # noqa: E402
from src.pipeline import ddl  # noqa: E402
from src.pipeline.engine import make_engine  # noqa: E402

FX_TABLE = "ref_fx_rate_daily"
FX_COLS = [("rate_date", "DATE"), ("from_currency", "STRING"), ("to_currency", "STRING"), ("rate", "DECIMAL(18,8)")]


def window(args) -> tuple[dt.date, dt.date]:
    if args.mode == "history":
        start, end = cm.parse_date(args.start), cm.parse_date(args.end)
        if not start or not end:
            raise ValueError("--mode history needs --start and --end")
        return start, end
    d = cm.resolve_snapshot_date(args.snapshot_date, args.run_date)
    return d, d


def stage(start: dt.date, end: dt.date, root: Path, out_dir: Path) -> dict[str, int]:
    """Generate the window and write one parquet file per bronze table (+ FX). Returns row counts."""
    import pyarrow.parquet as pq

    from src.synth.generate import bronze_schema, fx_rows, iter_extracts, to_arrow, arrow_schema

    schema = bronze_schema(root)
    schema[FX_TABLE] = FX_COLS
    writers = {t: pq.ParquetWriter(str(out_dir / f"{t}.parquet"), arrow_schema(cols)) for t, cols in schema.items()}
    counts = {t: 0 for t in schema}
    t0 = time.monotonic()
    try:
        for day, tables, state in iter_extracts(start, end, root):
            tables = dict(tables)
            tables[FX_TABLE] = fx_rows(state)
            for t, df in tables.items():
                if len(df):
                    writers[t].write_table(to_arrow(df, schema[t]))
                    counts[t] += len(df)
            cm.log("land", f"generated {day} ({sum(len(v) for v in tables.values())} rows, "
                           f"{time.monotonic() - t0:.0f}s elapsed)")
    finally:
        for wr in writers.values():
            wr.close()
    return counts


def main(argv: list[str] | None = None) -> None:
    ap = cm.parser(__doc__.splitlines()[0])
    ap.add_argument("--mode", choices=["history", "daily"], required=True)
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--snapshot-date", default=None)
    ap.add_argument("--run-date", default=None)
    args = cm.parse(ap, argv)
    from src.synth import constants as C
    from src.synth.generate import bronze_schema, cast_select

    start, end = window(args)
    if start < C.SIM_START:
        raise ValueError(f"the simulation starts {C.SIM_START}; cannot land {start}")
    eng = make_engine(args.profile, args.warehouse_id)
    sch = cm.schemas(args)
    cat = args.catalog
    tag = f"run_{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%S}_{uuid.uuid4().hex[:6]}"
    vol = f"/Volumes/{cat}/{sch['bronze']}/landing/{tag}"
    mounted = Path(f"/Volumes/{cat}/{sch['bronze']}/landing").is_dir()   # UC volume FUSE mount (job compute)
    local = Path(vol) if mounted else Path(tempfile.mkdtemp(prefix="erpinv_land_"))
    local.mkdir(parents=True, exist_ok=True)
    cm.log("land", f"mode={args.mode} window={start}..{end} engine={eng.name} staging={vol}")
    w = None
    try:
        counts = stage(start, end, args.root, local)
        if local != Path(vol):
            w = cm.workspace_client(args.profile)
            for f in sorted(local.glob("*.parquet")):
                with open(f, "rb") as fh:
                    cm.retry(lambda: w.files.upload(f"{vol}/{f.name}", fh, overwrite=True), what=f"upload {f.name}")
            cm.log("land", f"uploaded {len(list(local.glob('*.parquet')))} parquet files to {vol}")
        schema = bronze_schema(args.root)
        results = []
        for t, cols in sorted(schema.items()):
            part = "extract_date" if t == "extract_manifest" else "_extract_date"
            target = ddl.fq(cat, sch["bronze"], t)
            eng.execute(f"INSERT INTO {target} REPLACE WHERE {part} BETWEEN :start AND :end "
                        f"SELECT {cast_select(cols)} FROM parquet.`{vol}/{t}.parquet`", {"start": start, "end": end})
            n = eng.execute(f"SELECT count(*) AS n FROM {target} WHERE {part} BETWEEN :start AND :end",
                            {"start": start, "end": end})[0]["n"]
            if int(n) != counts[t]:
                raise RuntimeError(f"{t}: landed {n} rows but generated {counts[t]}")
            results.append([t, counts[t], n])
        fx_target = ddl.fq(cat, sch["gold"], FX_TABLE)
        eng.execute(f"INSERT INTO {fx_target} REPLACE WHERE rate_date BETWEEN :start AND :end "
                    f"SELECT {cast_select(FX_COLS)} FROM parquet.`{vol}/{FX_TABLE}.parquet`", {"start": start, "end": end})
        results.append([f"gold.{FX_TABLE}", counts[FX_TABLE], counts[FX_TABLE]])
        missing = sorted(f"{s} {d}" for s, d in C.MISSING_EXTRACTS if start <= d <= end)
        cm.print_table(["table", "generated rows", "landed rows"], results,
                       title=f"bronze landing {start}..{end}" + (f" (planted missing extract: {', '.join(missing)})"
                                                                   if missing else ""))
    finally:
        if local == Path(vol):
            shutil.rmtree(local, ignore_errors=True)
        else:
            shutil.rmtree(local, ignore_errors=True)
            if w is not None:
                try:
                    for e in w.files.list_directory_contents(vol):
                        w.files.delete(e.path)
                    w.files.delete_directory(vol)
                except Exception as exc:  # noqa: BLE001 - staging cleanup only
                    cm.log("warn", f"could not remove staging {vol}: {exc}")


if __name__ == "__main__":
    main()

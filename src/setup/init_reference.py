"""Setup task: schemas, every contract table, reference data and app_settings.

    python src/setup/init_reference.py --catalog <catalog> --profile DEFAULT --warehouse-id <id> \
        [--history-start 2026-09-11 --history-end 2026-12-09] [--setting key=value ...]

1. CREATE SCHEMA IF NOT EXISTS erp_inv_bronze | silver | gold | serving; managed volume erp_inv_bronze.landing
   (staging for land.py).
2. Bronze tables from model/sources.yml, reference / silver / gold tables from model/warehouse.yml (primary-key
   columns NOT NULL, partitioning, Change Data Feed on the TRIGGERED-synced tables). Existing tables must match.
3. Static reference data (generator defaults): ref_source_system, ref_item_category_map, ref_source_status_map,
   ref_customer_xref, ref_item_xref, dim_stock_status, dim_date — replaced on every install.
4. ref_nettable_rule: version 1 (AVAILABLE nettable for both holding types) is inserted only when absent —
   approved later versions are never touched.
5. app_settings: the keys of contracts/api.md "Fixed names" (setup_job_id, daily_job_id, lakebase_project,
   metric_view, history_start, history_end) merged from --setting key=value.
Runs on Spark inside the job, or on a SQL warehouse from a laptop. Never calls sys.exit(0).
"""
from __future__ import annotations

import os
import sys


def _root() -> str:
    """Bundle root from --root (spark_python_task), else two levels above this file."""
    for i, a in enumerate(sys.argv):
        if a == "--root" and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith("--root="):
            return a.split("=", 1)[1]
    try:
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    except NameError:  # pragma: no cover - exec'd without __file__
        return os.getcwd()


if _root() not in sys.path:
    sys.path.insert(0, _root())

from src.setup import common as cm  # noqa: E402
from src.pipeline import ddl  # noqa: E402
from src.pipeline.engine import make_engine  # noqa: E402

SCHEMA_COMMENTS = {
    "bronze": "Multi-ERP inventory snapshot - landed ERP extracts, stored the way each ERP stores them",
    "silver": "Multi-ERP inventory snapshot - conformed atomic positions and orgs",
    "gold": "Multi-ERP inventory snapshot - reference data, dimensions, daily snapshot fact, aggregates, DQ",
    "serving": "Multi-ERP inventory snapshot - Lakebase synced-table entries (Postgres schema of the same name)",
}


def values_insert(fq_table: str, cols: list[tuple[str, str]], rows: list[dict], overwrite: bool = True) -> str:
    """INSERT … SELECT CAST(...) FROM VALUES — one code path for Spark and the warehouse."""
    names = [c for c, _ in cols]
    vals = ",\n".join("(" + ", ".join(cm.sql_lit(r.get(n)) for n in names) + ")" for r in rows)
    sel = ", ".join(f"CAST(v.{ddl.q(n)} AS {t}) AS {ddl.q(n)}" for n, t in cols)
    verb = "INSERT OVERWRITE" if overwrite else "INSERT INTO"
    return f"{verb} {fq_table}\nSELECT {sel}\nFROM VALUES\n{vals}\nAS v({', '.join(ddl.q(n) for n in names)})"


def records(df) -> list[dict]:
    import pandas as pd

    out = []
    for r in df.to_dict(orient="records"):
        out.append({k: (None if (v is None or (isinstance(v, float) and pd.isna(v))) else
                        (bool(v) if type(v).__name__ == "bool_" else v)) for k, v in r.items()})
    return out


def parse_settings(pairs: list[str]) -> dict[str, str]:
    out = {}
    for p in pairs:
        if "=" not in p:
            raise ValueError(f"--setting expects key=value, got {p!r}")
        k, v = p.split("=", 1)
        if k.strip():
            out[k.strip()] = v.strip()
    return out


def main(argv: list[str] | None = None) -> None:
    ap = cm.parser(__doc__.splitlines()[0])
    ap.add_argument("--history-start", default=None)
    ap.add_argument("--history-end", default=None)
    ap.add_argument("--setting", action="append", default=[], help="key=value stored in gold.app_settings")
    args = cm.parse(ap, argv)
    root = args.root
    eng = make_engine(args.profile, args.warehouse_id)
    sch = cm.schemas(args)
    cat = args.catalog
    cm.log("init", f"engine={eng.name} catalog={cat} schemas={sch}")

    for layer, s in sch.items():
        eng.execute(f"CREATE SCHEMA IF NOT EXISTS {ddl.q(cat)}.{ddl.q(s)} COMMENT {cm.sql_lit(SCHEMA_COMMENTS[layer])}")
    eng.execute(f"CREATE VOLUME IF NOT EXISTS {ddl.fq(cat, sch['bronze'], 'landing')} "
                "COMMENT 'Staging for land.py (parquet files of one landing run; removed after the insert)'")

    src_model = ddl.sources_model(root)
    wh_model = ddl.warehouse_model(root)
    rows = []
    for t in src_model["tables"]:
        res = ddl.ensure_table(eng, ddl.bronze_ddl(src_model, cat, sch["bronze"], t), cat, sch["bronze"], t,
                               ddl.expected_columns_bronze(src_model, t), cdf=False)
        rows.append(["bronze", t, res])
    for t in ddl.warehouse_tables(wh_model):
        layer = wh_model["tables"][t]["layer"]
        res = ddl.ensure_table(eng, ddl.warehouse_ddl(wh_model, cat, sch, t), cat, sch[layer], t,
                               ddl.expected_columns_warehouse(wh_model, t), cdf=t in ddl.TRIGGERED_SYNC)
        rows.append([layer, t, res + (" (CDF)" if t in ddl.TRIGGERED_SYNC else "")])
    cm.print_table(["layer", "table", "result"], rows, title="contract tables")

    import numpy as np

    from src.synth import constants as C
    from src.synth import master as M
    from src.synth import reference as R

    m = M.build(np.random.default_rng(C.SEED))
    static = R.static_tables(m)
    ref_rows = []
    for name, df in static.items():
        cols = ddl.expected_columns_warehouse(wh_model, name)
        layer = wh_model["tables"][name]["layer"]
        fq_t = ddl.fq(cat, sch[layer], name)
        if name == "ref_nettable_rule":
            have = eng.execute(f"SELECT count(*) AS n FROM {fq_t} WHERE rule_version = 1")[0]["n"]
            if int(have):
                ref_rows.append([name, f"version 1 present ({have} rules) - kept"])
                continue
            eng.execute(values_insert(fq_t, cols, records(df), overwrite=False))
            ref_rows.append([name, f"seeded version 1 ({len(df)} rules, effective {C.SIM_START})"])
            continue
        recs = records(df)
        for i in range(0, len(recs), 1000):
            eng.execute(values_insert(fq_t, cols, recs[i:i + 1000], overwrite=(i == 0)))
        ref_rows.append([name, f"{len(df)} rows"])
    cm.print_table(["reference table", "result"], ref_rows, title="reference data")

    settings = parse_settings(args.setting)
    if args.history_start:
        settings["history_start"] = args.history_start
    if args.history_end:
        settings["history_end"] = args.history_end
    settings.setdefault("lakebase_project", args.lakebase_project)
    settings.setdefault("metric_view", f"{cat}.{sch['gold']}.mv_inventory_snapshot")
    upsert_settings(eng, cat, sch["gold"], settings)
    cm.print_table(["app_settings key", "value"], sorted(settings.items()), title="app_settings merged")


def upsert_settings(eng, catalog: str, gold: str, settings: dict[str, str]) -> None:
    if not settings:
        return
    src = " UNION ALL ".join(f"SELECT {cm.sql_lit(k)} AS key, {cm.sql_lit(v)} AS value" for k, v in sorted(settings.items()))
    eng.execute(f"MERGE INTO {ddl.fq(catalog, gold, 'app_settings')} t USING ({src}) s ON t.key = s.key "
                "WHEN MATCHED THEN UPDATE SET t.value = s.value, t.updated_at = current_timestamp() "
                "WHEN NOT MATCHED THEN INSERT (key, value, updated_at) VALUES (s.key, s.value, current_timestamp())")


if __name__ == "__main__":
    main()

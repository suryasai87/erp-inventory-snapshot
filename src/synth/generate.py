"""Deterministic bronze generator: ``generate(start, end)`` → every bronze table of model/sources.yml for every
date in the window, plus ``extract_manifest`` and the daily FX rates.

The simulation always starts at SIM_START, so day N depends only on the seed and days < N: emitting one day
gives exactly the rows of that day inside any longer window (tests prove it). Columns and their order come from
model/sources.yml; DECIMAL and TIMESTAMP values are exact strings (cast by the landing SQL), so nothing depends on
platform float formatting.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Iterator

import pandas as pd

from . import constants as C
from .encode import encode_day, fmt_scaled
from .sim import DayState, Simulation, extract_exists

FAMILY_PREFIX = {"JDE_E1": "jde_", "ORACLE_EBS": "ora_", "SAP_S4": "sap_"}
LANDING = [("_source_system", "STRING"), ("_extract_date", "DATE"), ("_extract_ts", "TIMESTAMP")]


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_sources(root: Path | None = None) -> dict:
    import yaml

    with open(Path(root or repo_root()) / "model" / "sources.yml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def bronze_schema(root: Path | None = None) -> dict[str, list[tuple[str, str]]]:
    """{table: [(column, spark type)]} including the landing columns (except extract_manifest)."""
    spec = load_sources(root)
    out = {}
    for name, t in spec["tables"].items():
        cols = [(c["name"], str(c["type"]).upper()) for c in t["columns"]]
        if not t.get("no_landing_columns"):
            cols = cols + LANDING
        out[name] = cols
    return out


def family_tables(root: Path | None = None) -> dict[str, list[str]]:
    spec = load_sources(root)
    out: dict[str, list[str]] = {"JDE_E1": [], "ORACLE_EBS": [], "SAP_S4": []}
    for name, t in spec["tables"].items():
        if t["family"] in out:
            out[t["family"]].append(name)
    return out


def extract_ts(src: str, day: dt.date) -> str:
    k = C.SOURCES.index(src)
    return f"{day.isoformat()}T02:{10 + 7 * k:02d}:00Z"


def landed_at(src: str, day: dt.date) -> str:
    k = C.SOURCES.index(src)
    return f"{day.isoformat()}T03:{5 + 7 * k:02d}:00Z"


def fx_rows(state: DayState) -> pd.DataFrame:
    cur = sorted(state.fx_e8)
    return pd.DataFrame({"rate_date": [state.day] * len(cur), "from_currency": cur, "to_currency": ["USD"] * len(cur),
                         "rate": fmt_scaled([state.fx_e8[c] for c in cur], 8, 8)})


def day_extract(sim: Simulation, state: DayState, schema: dict, families: dict) -> dict[str, pd.DataFrame]:
    """All bronze rows landed for ``state.day`` (every source whose extract exists), manifest included."""
    day = state.day
    present = [s for s in C.SOURCES if extract_exists(s, day)]
    enc = encode_day(sim.m, state, present)
    tables: dict[str, list[pd.DataFrame]] = {}
    manifest = []
    for src in present:
        fam = C.PLATFORM[src]
        for tname in families[fam]:
            df = enc[src].get(tname)
            if df is None:
                raise KeyError(f"encoder for {fam} did not produce {tname}")
            cols = [c for c, _ in schema[tname] if not c.startswith("_")]
            missing = [c for c in cols if c not in df.columns]
            extra = [c for c in df.columns if c not in cols]
            if missing or extra:
                raise ValueError(f"{tname}: encoder columns differ from model/sources.yml (missing {missing}, extra {extra})")
            df = df[cols].copy()
            df["_source_system"] = src
            df["_extract_date"] = day
            df["_extract_ts"] = extract_ts(src, day)
            tables.setdefault(tname, []).append(df)
            manifest.append({"source_system": src, "extract_date": day, "table_name": tname, "row_count": len(df),
                             "landed_at": landed_at(src, day)})
    out = {t: pd.concat(parts, ignore_index=True) for t, parts in tables.items()}
    for fam, names in families.items():
        for t in names:
            if t not in out:
                cols = [c for c, _ in schema[t]]
                out[t] = pd.DataFrame(columns=cols)
    out["extract_manifest"] = pd.DataFrame(manifest, columns=[c for c, _ in schema["extract_manifest"]])
    return out


def iter_extracts(start: dt.date, end: dt.date, root: Path | None = None,
                  sim: Simulation | None = None) -> Iterator[tuple[dt.date, dict[str, pd.DataFrame], DayState]]:
    """Yield (day, {table: rows}, truth state) for every day in [start, end]."""
    if start < C.SIM_START:
        raise ValueError(f"start {start} is before the simulation start {C.SIM_START}")
    schema = bronze_schema(root)
    fams = family_tables(root)
    sim = sim or Simulation()
    for state in sim.run(end):
        if state.day < start:
            continue
        yield state.day, day_extract(sim, state, schema, fams), state


def generate(start: dt.date, end: dt.date, root: Path | None = None) -> dict[str, pd.DataFrame]:
    """Every bronze table (and ``ref_fx_rate_daily``) for the whole window, concatenated."""
    acc: dict[str, list[pd.DataFrame]] = {}
    for _day, tables, state in iter_extracts(start, end, root):
        for t, df in tables.items():
            acc.setdefault(t, []).append(df)
        acc.setdefault("ref_fx_rate_daily", []).append(fx_rows(state))
    return {t: pd.concat(v, ignore_index=True) for t, v in acc.items()}


# ------------------------------------------------------------------------------------------- Arrow / parquet
def arrow_schema(cols: list[tuple[str, str]]):
    import pyarrow as pa

    fields = []
    for name, typ in cols:
        t = typ.upper()
        if t == "BIGINT":
            fields.append(pa.field(name, pa.int64()))
        elif t == "INT":
            fields.append(pa.field(name, pa.int32()))
        elif t == "DATE":
            fields.append(pa.field(name, pa.date32()))
        elif t == "BOOLEAN":
            fields.append(pa.field(name, pa.bool_()))
        else:                      # STRING, DECIMAL(p,s) and TIMESTAMP travel as exact text
            fields.append(pa.field(name, pa.string()))
    return pa.schema(fields)


def to_arrow(df: pd.DataFrame, cols: list[tuple[str, str]]):
    import pyarrow as pa

    sch = arrow_schema(cols)
    arrays = []
    for f in sch:
        s = df[f.name] if f.name in df.columns else pd.Series([None] * len(df))
        vals = [None if (v is None or (isinstance(v, float) and v != v)) else v for v in s.tolist()]
        if pa.types.is_string(f.type):
            vals = [None if v is None else str(v) for v in vals]
        arrays.append(pa.array(vals, type=f.type))
    return pa.Table.from_arrays(arrays, schema=sch)


def cast_select(cols: list[tuple[str, str]]) -> str:
    """SELECT list that casts the parquet text columns back to the contract types."""
    parts = []
    for name, typ in cols:
        t = typ.upper()
        if t.startswith("DECIMAL") or t == "TIMESTAMP":
            parts.append(f"CAST(`{name}` AS {t}) AS `{name}`")
        else:
            parts.append(f"`{name}`")
    return ", ".join(parts)

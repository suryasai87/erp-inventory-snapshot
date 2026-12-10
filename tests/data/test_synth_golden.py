"""Calibration golden: row counts per bronze table over the full history window and the expected fact totals per
source × category on 2026-12-09 must reproduce tests/data/golden_counts.json bit for bit (macOS and Linux).

Regenerate deliberately (after an intended generator change) with ``ERPINV_UPDATE_GOLDEN=1 pytest tests/data``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from src.synth import constants as C
from src.synth.generate import bronze_schema, iter_extracts

GOLDEN = Path(__file__).with_name("golden_counts.json")


def _counts(root) -> dict:
    schema = bronze_schema(root)
    counts = {t: 0 for t in schema}
    for _day, tables, _state in iter_extracts(C.SIM_START, C.HISTORY_END, root):
        for t, df in tables.items():
            counts[t] += len(df)
    return counts


def _totals(fact) -> dict:
    out = {}
    g = fact.groupby(["source_system", "inventory_category"], sort=True)
    for (src, cat), df in g:
        out[f"{src}|{cat}"] = {
            "rows": int(len(df)),
            "on_hand_qty_milli": int(df["on_hand_qty"].sum()),
            "nettable_qty_milli": int(df["nettable_qty"].sum()),
            "on_hand_value_cents": int(df["on_hand_value_usd"].sum()),
            "nettable_value_cents": int(df["nettable_value_usd"].sum()),
        }
    return out


def test_golden_counts(root, oracle_days):
    fact, _info = oracle_days[C.HISTORY_END]
    got = {"window": [C.SIM_START.isoformat(), C.HISTORY_END.isoformat()], "seed": C.SEED,
           "bronze_rows": _counts(root), "fact_totals_2026_12_09": _totals(fact)}
    if os.environ.get("ERPINV_UPDATE_GOLDEN") == "1":
        GOLDEN.write_text(json.dumps(got, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    assert GOLDEN.exists(), "tests/data/golden_counts.json is missing (create it with ERPINV_UPDATE_GOLDEN=1)"
    want = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert got == want


def test_calibration_targets(oracle_days):
    """contracts/synthetic_spec.md calibration on 2026-12-09 (all ERPs)."""
    fact, info = oracle_days[C.HISTORY_END]
    value = fact["on_hand_value_usd"].sum() / 100
    nett = fact["nettable_value_usd"].sum() / 100
    fg = fact[fact["inventory_category"] == "FG"]["on_hand_value_usd"].sum() / 100
    cons_fg = fact[(fact["inventory_category"] == "FG") & (fact["holding_type"] == "CUSTOMER_CONSIGNMENT")][
        "on_hand_value_usd"].sum() / 100
    assert 180e6 <= value <= 260e6
    assert 0.82 <= nett / value <= 0.92
    assert 0.70 <= fg / value <= 0.80
    assert 0.35 <= cons_fg / fg <= 0.50
    assert 10_000 <= len(fact) <= 12_000
    assert sum(info["positions"].values()) >= 20_000

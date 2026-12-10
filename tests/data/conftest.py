"""Shared, session-cached generator output for the data tests (offline: no workspace, no Spark)."""
from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.pop("DATABRICKS_HOST", None)

STORY_DAYS = {dt.date(2026, 9, 11), dt.date(2026, 11, 1), dt.date(2026, 11, 20), dt.date(2026, 11, 21),
              dt.date(2026, 11, 24), dt.date(2026, 11, 25), dt.date(2026, 11, 29), dt.date(2026, 11, 30),
              dt.date(2026, 12, 3), dt.date(2026, 12, 4), dt.date(2026, 12, 7), dt.date(2026, 12, 9)}


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def short_window():
    from src.synth.generate import generate

    return generate(dt.date(2026, 9, 11), dt.date(2026, 9, 14), ROOT)


@pytest.fixture(scope="session")
def quarantine_window():
    """Extracts around story S2 (ORA_INTL quarantine from 2026-11-25) and S1 (JDE_AMER missing 2026-11-21)."""
    from src.synth.generate import generate

    return generate(dt.date(2026, 11, 20), dt.date(2026, 11, 26), ROOT)


@pytest.fixture(scope="session")
def oracle_days():
    """{date: (expected fact, info)} for the story dates, from one walk of the truth."""
    from src.synth import constants as C
    from src.synth.oracle import Oracle

    out = {}
    for day, fact, info in Oracle().run(C.SIM_START, C.HISTORY_END, only=STORY_DAYS, keep_positions=STORY_DAYS):
        out[day] = (fact, info)
    return out

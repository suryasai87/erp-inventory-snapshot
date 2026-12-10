"""Generator determinism: identical rows on every run; a one-day emit equals that day's slice of a window."""
from __future__ import annotations

import datetime as dt

import pandas as pd

from src.synth import constants as C
from src.synth.generate import bronze_schema, generate


def _frames_equal(a: dict, b: dict) -> None:
    assert sorted(a) == sorted(b)
    for t in a:
        pd.testing.assert_frame_equal(a[t].reset_index(drop=True), b[t].reset_index(drop=True), check_dtype=False,
                                      obj=t)


def test_two_runs_identical(short_window, root):
    again = generate(dt.date(2026, 9, 11), dt.date(2026, 9, 14), root)
    _frames_equal(short_window, again)


def test_one_day_equals_slice_of_window(short_window, root):
    day = dt.date(2026, 9, 13)
    one = generate(day, day, root)
    for t, df in one.items():
        col = "rate_date" if t == "ref_fx_rate_daily" else ("extract_date" if t == "extract_manifest" else "_extract_date")
        sl = short_window[t][short_window[t][col] == day].reset_index(drop=True)
        pd.testing.assert_frame_equal(df.reset_index(drop=True), sl, check_dtype=False, obj=t)


def test_missing_extract_day_is_absent_and_window_slice_matches(quarantine_window, root):
    day = C.S1_MISSING[1]
    one = generate(day, day, root)
    assert not (one["jde_f41021"]["_source_system"] == "JDE_AMER").any()
    man = one["extract_manifest"]
    assert set(man["source_system"]) == set(C.SOURCES) - {"JDE_AMER"}
    sl = quarantine_window["jde_f41021"][quarantine_window["jde_f41021"]["_extract_date"] == day].reset_index(drop=True)
    pd.testing.assert_frame_equal(one["jde_f41021"].reset_index(drop=True), sl, check_dtype=False)


def test_columns_follow_model_sources(short_window, root):
    schema = bronze_schema(root)
    for t, cols in schema.items():
        assert list(short_window[t].columns) == [c for c, _ in cols], t


def test_every_extract_has_a_manifest_row_per_table(short_window, root):
    from src.synth.generate import family_tables

    fams = family_tables(root)
    man = short_window["extract_manifest"]
    for src in C.SOURCES:
        names = fams[C.PLATFORM[src]]
        for d in sorted(set(man["extract_date"])):
            got = man[(man["source_system"] == src) & (man["extract_date"] == d)]
            assert sorted(got["table_name"]) == sorted(names)
            for r in got.itertuples():
                t = short_window[r.table_name]
                assert r.row_count == int(((t["_source_system"] == src) & (t["_extract_date"] == d)).sum())

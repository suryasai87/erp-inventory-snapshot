"""Data-track hygiene: no placeholder markers or fakes in shipped code, no hard-coded people in jobs or scripts."""
from __future__ import annotations

import re

WORDS = re.compile(r"\b(" + "TO" + "DO" + "|" + "FIX" + "ME" + ")\\b|" + "mo" + "ck", re.IGNORECASE)
PEOPLE = re.compile(r"[A-Za-z0-9._%+-]+@databricks\.com|" + "sury" + "asai", re.IGNORECASE)


def _files(root):
    for base in ("src", "tests/data", "tests/pipeline", "tests/setup"):
        yield from (p for p in (root / base).rglob("*") if p.suffix in (".py", ".sql", ".yml", ".json"))
    yield root / "resources" / "jobs.yml"
    yield root / "scripts" / "export_snapshot.py"


def test_no_placeholders_or_fakes(root):
    hits = [f"{p.relative_to(root)}:{i}" for p in _files(root)
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if WORDS.search(line)]
    assert not hits, hits


def test_no_hard_coded_people(root):
    hits = [f"{p.relative_to(root)}:{i}" for p in _files(root)
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if PEOPLE.search(line)]
    assert not hits, hits

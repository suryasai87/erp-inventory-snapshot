#!/usr/bin/env python3
"""Copy the model contracts into the app (Databricks Apps deploy only ``source_code_path`` = ``app/``).

    python3 scripts/sync_model.py          copy model/{sources.yml,warehouse.yml,lakebase_app.sql} → app/backend/model/
    python3 scripts/sync_model.py --check  exit 1 if any shipped copy differs from its contract (CI / drift test)

The contracts in ``model/`` are the single source of truth; never edit the copies by hand.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "model"
DST = ROOT / "app" / "backend" / "model"
FILES = ("sources.yml", "warehouse.yml", "lakebase_app.sql")


def drift() -> list[str]:
    out = []
    for name in FILES:
        src, dst = SRC / name, DST / name
        if not dst.is_file() or src.read_bytes() != dst.read_bytes():
            out.append(name)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="only report drift (exit 1 if any)")
    args = ap.parse_args()
    if args.check:
        bad = drift()
        for name in bad:
            print(f"drift: app/backend/model/{name} != model/{name}", file=sys.stderr)
        return 1 if bad else 0
    DST.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copyfile(SRC / name, DST / name)
        print(f"copied model/{name} -> app/backend/model/{name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

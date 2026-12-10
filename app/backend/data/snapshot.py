"""The shipped snapshot tier — the third read tier, used when Lakebase and the warehouse are both unavailable.

Format (contracts/api.md "Shipped snapshot", written by ``scripts/export_snapshot.py``), directory
``app/backend/data/snapshot/`` (``ERPINV_SNAPSHOT_DIR`` overrides):

* ``manifest.json`` — ``{"exported_at", "latest_date", "catalog", "tables": {"<name>": <row count>}}``
* ``<name>.json.gz`` — gzip of ``{"table", "columns": [...], "rows": [[...], ...]}`` (dates ISO, decimals as numbers)

The files are loaded once per process (reloaded when they change) into an in-memory SQLite database that has every
contract table of ``model/warehouse.yml`` (empty when not shipped), so the SAME portable SQL the Lakebase and
warehouse tiers run answers here too (``core.sqlq``). The fact covers the latest date only, aggregates 90 days.
"""
from __future__ import annotations

import gzip
import json
import logging
import sqlite3
import threading
from pathlib import Path
from typing import Any

from backend.core import catalog
from backend.core.config import get_settings

log = logging.getLogger("erpinv.snapshot")

MANIFEST = "manifest.json"
_SQLITE_TYPE = {"STRING": "TEXT", "DATE": "TEXT", "BOOLEAN": "INTEGER", "INT": "INTEGER", "BIGINT": "INTEGER",
                "DOUBLE": "REAL", "JSON": "TEXT"}
_INDEXES = {
    "fact_inventory_snapshot_daily": [("snapshot_date", "source_system"), ("customer_key",), ("item_key",)],
    "agg_inventory_daily": [("snapshot_date",)],
    "inv_position_latest": [("source_system", "holding_type", "stock_status"), ("customer_key", "item_key")],
    "dim_customer": [("global_customer_id",)],
    "dim_item": [("global_item_id",)],
}


def snapshot_dir() -> Path:
    return Path(get_settings().snapshot_dir)


def manifest() -> dict[str, Any]:
    try:
        doc = json.loads((snapshot_dir() / MANIFEST).read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def available() -> bool:
    """A usable snapshot is shipped (manifest + at least the daily aggregate or the fact)."""
    d = snapshot_dir()
    return (d / MANIFEST).is_file() and any((d / f"{t}.json.gz").is_file()
                                            for t in ("agg_inventory_daily", "fact_inventory_snapshot_daily"))


def latest_date() -> str | None:
    v = manifest().get("latest_date")
    return str(v)[:10] if v else None


def _sqlite_type(t: str) -> str:
    if t.startswith("DECIMAL"):
        return "REAL"
    if t.startswith("TIMESTAMP"):
        return "TEXT"
    return _SQLITE_TYPE.get(t, "TEXT")


def _q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


class SnapshotEngine:
    """In-memory SQLite over the shipped files. Thread-safe (one connection, one lock); read-only after load."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.manifest = manifest()
        self.loaded: dict[str, int] = {}
        self.errors: dict[str, str] = {}
        self._lock = threading.Lock()
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        for name, spec in catalog.tables().items():
            cols = ", ".join(f"{_q(c)} {_sqlite_type(t)}" for c, t in spec.columns.items())
            self._db.execute(f"CREATE TABLE {_q(name)} ({cols})")
            self._load(name, spec)
            for idx, idx_cols in enumerate(_INDEXES.get(name, [])):
                self._db.execute(f"CREATE INDEX {_q(f'ix_{name}_{idx}')} ON {_q(name)} "
                                 f"({', '.join(_q(c) for c in idx_cols)})")
        self._db.commit()

    def _load(self, name: str, spec: catalog.TableSpec) -> None:
        path = self.directory / f"{name}.json.gz"
        if not path.is_file():
            return
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                doc = json.load(fh)
            columns = [str(c) for c in doc["columns"]]
            rows = doc["rows"]
            if not isinstance(rows, list):
                raise ValueError("rows is not a list")
        except Exception as exc:  # noqa: BLE001 — a corrupt file must never break the tier
            log.exception("unreadable snapshot file %s", path)
            self.errors[name] = f"{type(exc).__name__}: {str(exc)[:160]}"
            return
        keep = [(i, c) for i, c in enumerate(columns) if c in spec.columns]
        if not keep:
            self.errors[name] = "no contract columns in the file"
            return
        names = ", ".join(_q(c) for _, c in keep)
        marks = ", ".join("?" for _ in keep)

        def conv(v: Any) -> Any:
            if isinstance(v, bool):
                return int(v)
            if isinstance(v, (dict, list)):
                return json.dumps(v)
            return v

        self._db.executemany(f"INSERT INTO {_q(name)} ({names}) VALUES ({marks})",
                             ([conv(r[i]) if i < len(r) else None for i, _ in keep] for r in rows))
        self.loaded[name] = len(rows)

    def query(self, sql: str, params: dict[str, Any] | None = None) -> list[dict]:
        with self._lock:
            cur = self._db.execute(sql, params or {})
            cols = [d[0] for d in (cur.description or [])]
            return [dict(zip(cols, row)) for row in cur.fetchall()]


_engine: tuple[tuple, SnapshotEngine] | None = None
_engine_lock = threading.Lock()


def _fingerprint(d: Path) -> tuple:
    try:
        return (str(d),) + tuple(sorted((p.name, p.stat().st_mtime_ns, p.stat().st_size)
                                        for p in d.iterdir() if p.is_file()))
    except OSError:
        return (str(d),)


def engine() -> SnapshotEngine:
    """The (cached) engine for the current snapshot directory; rebuilt when any file changes."""
    global _engine
    d = snapshot_dir()
    fp = _fingerprint(d)
    with _engine_lock:
        if _engine is None or _engine[0] != fp:
            _engine = (fp, SnapshotEngine(d))
        return _engine[1]


def describe() -> dict[str, Any]:
    m = manifest()
    return {"available": available(), "latest_date": latest_date(), "exported_at": m.get("exported_at"),
            "catalog": m.get("catalog"), "tables": m.get("tables") or {}}


def clear_cache() -> None:
    global _engine
    with _engine_lock:
        _engine = None

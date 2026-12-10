"""Data-quality read views: per-date × source load audit and the DQ check results (contract §6)."""
from __future__ import annotations

from typing import Any

from backend.core import catalog
from backend.core.reader import Tier
from backend.core.sqlq import Where
from backend.views.common import HISTORY_DAYS, as_date, days_before, resolve_date


def audit(t: Tier, date_from: str | None, date_to: str | None) -> dict[str, Any]:
    latest = t.latest_date()
    to = date_to or latest
    if to is None:
        t.note("no snapshot has been loaded yet")
        return {"from": date_from, "to": None, "rows": []}
    frm = date_from or days_before(to, HISTORY_DAYS - 1)
    cols = ", ".join(f"a.{c}" for c in catalog.spec("snapshot_load_audit").columns)
    w = Where().cmp("a.snapshot_date", ">=", as_date(frm)).cmp("a.snapshot_date", "<=", as_date(to))
    rows = t.query(f"SELECT {cols} FROM {{snapshot_load_audit}} a{w.sql()} ORDER BY a.snapshot_date DESC, a.source_system",
                   w.params)
    return {"from": frm, "to": to, "rows": rows}


def checks(t: Tier, date: str | None) -> dict[str, Any]:
    d = resolve_date(t, date)
    if d is None:
        return {"date": None, "summary": {"pass": 0, "warn": 0, "fail": 0}, "rows": []}
    cols = ", ".join(f"d.{c}" for c in catalog.spec("dq_check_result").columns)
    rows = t.query(f"SELECT {cols} FROM {{dq_check_result}} d WHERE d.snapshot_date = :d "
                   "ORDER BY CASE d.status WHEN 'FAIL' THEN 0 WHEN 'WARN' THEN 1 ELSE 2 END, d.source_system, d.check_name",
                   {"d": as_date(d)})
    summary = {"pass": 0, "warn": 0, "fail": 0}
    for r in rows:
        k = str(r.get("status") or "").lower()
        if k in summary:
            summary[k] += 1
    return {"date": d, "summary": summary, "rows": rows}

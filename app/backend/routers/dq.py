"""Data-quality reads."""
from __future__ import annotations

from fastapi import APIRouter, Query

from backend.core.errors import ValidationFailed
from backend.routers.common import parse_date, safe_view
from backend.views import dq

router = APIRouter(prefix="/api/dq", tags=["dq"])


@router.get("/audit")
def audit(date_from: str | None = Query(None, alias="from"), date_to: str | None = Query(None, alias="to")) -> dict:
    frm, to = parse_date(date_from, "from"), parse_date(date_to, "to")
    if frm and to and frm > to:
        raise ValidationFailed("from must not be after to", code="invalid_range")
    return safe_view("dq.audit", lambda t: dq.audit(t, frm, to), lambda: {"from": frm, "to": to, "rows": []},
                     key=(frm, to))


@router.get("/checks")
def checks(date: str | None = None) -> dict:
    d = parse_date(date)
    return safe_view("dq.checks", lambda t: dq.checks(t, d),
                     lambda: {"date": d, "summary": {"pass": 0, "warn": 0, "fail": 0}, "rows": []}, key=(d,))

"""Inventory reads: overview, trend, snapshot grid (+ CSV export, row drill-down), customers, items."""
from __future__ import annotations

import csv
import io
from typing import Any, Iterator

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from backend.core import catalog
from backend.core.errors import ValidationFailed
from backend.routers.common import parse_date, parse_multi, parse_page, parse_text, require_value, safe_view
from backend.views import inventory as inv
from backend.views.common import InvFilters

router = APIRouter(prefix="/api", tags=["inventory"])


def _src(value: str | None) -> list[str]:
    return parse_multi(value, catalog.SOURCE_SYSTEMS, "source_system")


def _cat(value: str | None) -> list[str]:
    return parse_multi(value, catalog.categories(), "category")


def _hold(value: str | None) -> list[str]:
    return parse_multi(value, catalog.holding_types(), "holding")


def _sort(sort: str | None, direction: str | None) -> tuple[str, str]:
    s = (sort or "on_hand_value_usd").strip()
    if s not in inv.sort_whitelist():
        raise ValidationFailed(f"sort must be one of the snapshot columns (got {s[:60]!r})", code="invalid_sort")
    d = (direction or "desc").strip().lower()
    if d not in ("asc", "desc"):
        raise ValidationFailed("dir must be asc or desc", code="invalid_dir")
    return s, d


def _filters(source_system, category, holding, customer, item, non_nettable_only) -> InvFilters:
    return InvFilters(source_systems=_src(source_system), categories=_cat(category), holdings=_hold(holding),
                      customer=parse_text(customer, "customer"), item=parse_text(item, "item"),
                      non_nettable_only=bool(non_nettable_only))


@router.get("/overview")
def overview(date: str | None = None, source_system: str | None = None, category: str | None = None) -> dict:
    d, srcs, cats = parse_date(date), _src(source_system), _cat(category)
    return safe_view("overview", lambda t: inv.overview(t, d, srcs, cats),
                     lambda: {"date": d, "kpis": inv._overview_kpis({}), "matrix": [], "by_status": [],
                              "by_holding": [], "freshness": []},
                     key=(d, tuple(srcs), tuple(cats)))


@router.get("/trend")
def trend(date_from: str | None = Query(None, alias="from"), date_to: str | None = Query(None, alias="to"),
          source_system: str | None = None, category: str | None = None, holding: str | None = None) -> dict:
    frm, to = parse_date(date_from, "from"), parse_date(date_to, "to")
    if frm and to and frm > to:
        raise ValidationFailed("from must not be after to", code="invalid_range")
    srcs, cats, holds = _src(source_system), _cat(category), _hold(holding)
    return safe_view("trend", lambda t: inv.trend(t, frm, to, srcs, cats, holds),
                     lambda: {"from": frm, "to": to, "series": [], "by_source": []},
                     key=(frm, to, tuple(srcs), tuple(cats), tuple(holds)))


@router.get("/snapshot")
def snapshot(date: str | None = None, source_system: str | None = None, category: str | None = None,
             holding: str | None = None, customer: str | None = None, item: str | None = None,
             non_nettable_only: bool = False, sort: str | None = None, dir: str | None = None,  # noqa: A002
             page: int | None = None, page_size: int | None = None) -> dict:
    d = parse_date(date)
    f = _filters(source_system, category, holding, customer, item, non_nettable_only)
    s, direction = _sort(sort, dir)
    p, size = parse_page(page, page_size, 50, inv.MAX_PAGE_SIZE)
    return safe_view("snapshot", lambda t: inv.snapshot_page(t, d, f, s, direction, p, size),
                     lambda: {"date": d, "total": 0, "page": p, "page_size": size,
                              "totals": {k: 0.0 for k in ("on_hand_qty", "nettable_qty", "non_nettable_qty",
                                                          "on_hand_value_usd", "nettable_value_usd")}, "rows": []},
                     key=(d, f.key(), s, direction, p, size))


def _csv_value(v: Any) -> Any:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return v


@router.get("/snapshot/export.csv")
def snapshot_export(date: str | None = None, source_system: str | None = None, category: str | None = None,
                    holding: str | None = None, customer: str | None = None, item: str | None = None,
                    non_nettable_only: bool = False, sort: str | None = None,
                    dir: str | None = None) -> StreamingResponse:  # noqa: A002
    d = parse_date(date)
    f = _filters(source_system, category, holding, customer, item, non_nettable_only)
    s, direction = _sort(sort, dir)
    data = safe_view("snapshot.export", lambda t: inv.snapshot_export(t, d, f, s, direction),
                     lambda: {"date": d, "columns": inv.fact_columns() + list(inv.EXTRA_COLUMNS), "rows": [],
                              "truncated": False}, key=(d, f.key(), s, direction), cache=False)
    columns = data["columns"]

    def body() -> Iterator[str]:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(columns)
        yield buf.getvalue()
        for i in range(0, len(data["rows"]), 1000):
            buf.seek(0)
            buf.truncate()
            for r in data["rows"][i:i + 1000]:
                w.writerow([_csv_value(r.get(c)) for c in columns])
            yield buf.getvalue()

    src = data["source"]
    name = f"inventory_snapshot_{data.get('date') or 'none'}.csv"
    return StreamingResponse(body(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "X-Erpinv-Source-Tier": src["tier"], "X-Erpinv-As-Of": str(src.get("as_of") or ""),
        "X-Erpinv-Rows": str(len(data["rows"])), "X-Erpinv-Truncated": "true" if data.get("truncated") else "false",
        "Cache-Control": "no-store"})


@router.get("/snapshot/row")
def snapshot_row(date: str | None = None, source_system: str | None = None, customer_key: str | None = None,
                 item_key: str | None = None, category: str | None = None) -> dict:
    d = parse_date(date)
    src = require_value(source_system, "source_system", catalog.SOURCE_SYSTEMS)
    ck, ik = require_value(customer_key, "customer_key"), require_value(item_key, "item_key")
    cat = require_value(category, "category", catalog.categories())
    return safe_view("snapshot.row", lambda t: inv.snapshot_row(t, d, src, ck, ik, cat),
                     lambda: {"date": d, "row": None, "status_breakdown": [], "history": [], "lots": [],
                              "lots_note": "lot detail unavailable"},
                     key=(d, src, ck, ik, cat))


@router.get("/customers")
def customers(date: str | None = None, source_system: str | None = None, q: str | None = None,
              include_internal: bool = False, page: int | None = None, page_size: int | None = None) -> dict:
    d, srcs, text = parse_date(date), _src(source_system), parse_text(q, "q")
    p, size = parse_page(page, page_size, 50, inv.MAX_PAGE_SIZE)
    return safe_view("customers", lambda t: inv.customers(t, d, srcs, text, include_internal, p, size),
                     lambda: {"date": d, "total": 0, "page": p, "page_size": size, "rows": []},
                     key=(d, tuple(srcs), text, include_internal, p, size))


@router.get("/customers/{customer_key:path}")
def customer_detail(customer_key: str, date: str | None = None) -> dict:
    d = parse_date(date)
    ck = require_value(customer_key, "customer_key")
    return safe_view("customer", lambda t: inv.customer_detail(t, ck, d),
                     lambda: {"date": d, "customer": None, "kpis": {}, "items": [], "siblings": []}, key=(ck, d))


@router.get("/items")
def items(date: str | None = None, source_system: str | None = None, category: str | None = None,
          q: str | None = None, page: int | None = None, page_size: int | None = None) -> dict:
    d, srcs, cats, text = parse_date(date), _src(source_system), _cat(category), parse_text(q, "q")
    p, size = parse_page(page, page_size, 50, inv.MAX_PAGE_SIZE)
    return safe_view("items", lambda t: inv.items(t, d, srcs, cats, text, p, size),
                     lambda: {"date": d, "total": 0, "page": p, "page_size": size, "rows": []},
                     key=(d, tuple(srcs), tuple(cats), text, p, size))


@router.get("/items/{item_key:path}")
def item_detail(item_key: str, date: str | None = None) -> dict:
    d = parse_date(date)
    ik = require_value(item_key, "item_key")
    return safe_view("item", lambda t: inv.item_detail(t, ik, d),
                     lambda: {"date": d, "item": None, "kpis": {}, "by_customer": [], "global": [], "history": []},
                     key=(ik, d))

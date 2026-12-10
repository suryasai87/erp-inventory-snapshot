"""Shared pieces of the read views: filters, date resolution, measure lists and KPI arithmetic."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from backend.core import catalog
from backend.core.jsonutil import number
from backend.core.reader import SnapshotTier, Tier
from backend.core.sqlq import Where

# measures summed by the list / detail views (all on the fact)
SUM_MEASURES: tuple[str, ...] = ("on_hand_qty", "nettable_qty", "non_nettable_qty", "on_hand_value_usd",
                                 "nettable_value_usd", "non_nettable_value_usd", "expiring_30d_qty", "expired_qty")
HISTORY_DAYS = 90


def sums(alias: str = "f", columns: tuple[str, ...] = SUM_MEASURES) -> str:
    return ", ".join(f"COALESCE(SUM({alias}.{c}), 0) AS {c}" for c in columns)


def pct(part: Any, whole: Any) -> float | None:
    """Share as a 0–1 ratio (4 dp) — e.g. ``nettable_pct`` = nettable value / on-hand value — or None when the base
    is zero / unknown."""
    p, w = number(part), number(whole)
    if p is None or not w:
        return None
    return number(p / w, "nettable_pct")


def as_date(value: str | None) -> dt.date | None:
    return dt.date.fromisoformat(value) if value else None


def days_before(value: str, days: int) -> str:
    return (dt.date.fromisoformat(value) - dt.timedelta(days=days)).isoformat()


@dataclass
class InvFilters:
    source_systems: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    holdings: list[str] = field(default_factory=list)
    customer: str | None = None
    item: str | None = None
    non_nettable_only: bool = False

    def key(self) -> tuple:
        return (tuple(self.source_systems), tuple(self.categories), tuple(self.holdings), self.customer, self.item,
                self.non_nettable_only)

    def apply(self, w: Where, f: str = "f", c: str | None = "c", i: str | None = "i") -> Where:
        if self.source_systems:
            w.in_(f"{f}.source_system", self.source_systems)
        if self.categories:
            w.in_(f"{f}.inventory_category", self.categories)
        if self.holdings:
            w.in_(f"{f}.holding_type", self.holdings)
        if self.customer:
            w.match_key_or_text(f"{f}.customer_key", [f"{c}.customer_name"] if c else [], self.customer)
        if self.item:
            w.match_key_or_text(f"{f}.item_key", [f"{i}.item_number", f"{i}.item_description"] if i else [], self.item)
        if self.non_nettable_only:
            w.raw(f"{f}.non_nettable_qty <> 0")
        return w


def resolve_date(t: Tier, requested: str | None) -> str | None:
    """The snapshot date a view reports on (default: the tier's latest). Notes when the snapshot tier can't cover it."""
    latest = t.latest_date()
    d = requested or latest
    if isinstance(t, SnapshotTier) and requested and requested != latest:
        t.note(f"date {requested} is outside the shipped snapshot (fact rows for {latest or 'no date'} only)")
    if d is None:
        t.note("no snapshot has been loaded yet")
    return d


def kpis_from(row: dict | None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    r = row or {}
    out = {
        "on_hand_value_usd": number(r.get("on_hand_value_usd") or 0, "on_hand_value_usd"),
        "nettable_value_usd": number(r.get("nettable_value_usd") or 0, "nettable_value_usd"),
        "non_nettable_value_usd": number(r.get("non_nettable_value_usd") or 0, "non_nettable_value_usd"),
        "nettable_pct": pct(r.get("nettable_value_usd"), r.get("on_hand_value_usd")),
        "on_hand_qty": number(r.get("on_hand_qty") or 0, "on_hand_qty"),
        "nettable_qty": number(r.get("nettable_qty") or 0, "nettable_qty"),
        "non_nettable_qty": number(r.get("non_nettable_qty") or 0, "non_nettable_qty"),
        "expiring_30d_qty": number(r.get("expiring_30d_qty") or 0, "expiring_30d_qty"),
        "expired_qty": number(r.get("expired_qty") or 0, "expired_qty"),
    }
    out.update(extra or {})
    return out


def zero_nulls(row: dict, columns: tuple[str, ...] = SUM_MEASURES) -> dict:
    for c in columns:
        if c in row and row[c] is None:
            row[c] = 0.0
    return row


def category_order() -> dict[str, int]:
    return {c: i for i, c in enumerate(catalog.categories())}

"""JSON-safe values for rows coming from Postgres (Decimal / date / datetime / bool), the warehouse (strings) or the
snapshot engine (sqlite floats / ints / ISO text).

Every tier is normalised to the same primitives so views never care where a row came from:
DATE → ``"YYYY-MM-DD"``, TIMESTAMP → ``"YYYY-MM-DDTHH:MM:SSZ"`` (UTC), DECIMAL/DOUBLE → float (NaN/inf → None),
INT/BIGINT → int, BOOLEAN → bool, STRING → str. Quantities are rounded to 4 dp and USD values to 2 dp by column
name (``*_qty`` / ``qty`` → 4, ``*_usd`` → 2, ``*_pct`` ratios 0–1 → 4).
"""
from __future__ import annotations

import datetime as dt
import decimal
import json
import math
from typing import Any


def iso_ts(value: dt.datetime) -> str:
    if value.tzinfo is not None:
        value = value.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return value.replace(microsecond=0).isoformat() + "Z"


def parse_ts(value: Any) -> dt.datetime | None:
    """Any timestamp representation → naive UTC datetime (None on failure)."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.astimezone(dt.timezone.utc).replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day)
    text = str(value).strip()
    if not text:
        return None
    text = text.replace(" ", "T", 1)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = dt.datetime.fromisoformat(text[:19])
        except ValueError:
            return None
    return parsed.astimezone(dt.timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed


def parse_date(value: Any) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return parse_ts(value).date()  # type: ignore[union-attr]
    if isinstance(value, dt.date):
        return value
    text = str(value).strip()
    if len(text) >= 10:
        try:
            return dt.date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def digits_for(column: str) -> int | None:
    """Rounding rule by column name: quantities 4 dp, USD values 2 dp, ``*_pct`` ratios (0–1) 4 dp."""
    c = column.lower()
    if c == "qty" or c.endswith("_qty") or c.endswith("_pct"):
        return 4
    if c.endswith("_usd"):
        return 2
    return None


def number(value: Any, column: str | None = None) -> float | None:
    if value is None or isinstance(value, bool):
        return None if value is None else float(value)
    try:
        f = float(value)
    except (TypeError, ValueError, decimal.InvalidOperation):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    nd = digits_for(column) if column else None
    if nd is not None:
        f = round(f, nd)
        if f == 0:
            f = 0.0          # no "-0.0" in JSON
    return f


def clean(obj: Any) -> Any:
    """Recursively convert to JSON primitives (generic — no column contract)."""
    if obj is None or isinstance(obj, (str, bool)):
        return obj
    if isinstance(obj, int):
        return int(obj)
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [clean(v) for v in obj]
    if isinstance(obj, float):
        return None if math.isnan(obj) or math.isinf(obj) else obj
    if isinstance(obj, decimal.Decimal):
        f = float(obj)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(obj, dt.datetime):
        return iso_ts(obj)
    if isinstance(obj, dt.date):
        return obj.isoformat()
    if isinstance(obj, (bytes, bytearray, memoryview)):
        return bytes(obj).decode("utf-8", errors="replace")
    return str(obj)


def coerce(value: Any, type_name: str, column: str | None = None) -> Any:
    """Normalise one value to its contract type (shared by every tier)."""
    if value is None:
        return None
    t = type_name.upper()
    try:
        if t == "STRING":
            if isinstance(value, (dt.datetime, dt.date)):
                return clean(value)
            return value if isinstance(value, str) else str(clean(value))
        if t.startswith("DECIMAL") or t in ("DOUBLE", "FLOAT", "NUMERIC", "REAL"):
            return number(value, column)
        if t in ("INT", "BIGINT", "SMALLINT", "TINYINT", "LONG", "INTEGER"):
            if isinstance(value, bool):
                return int(value)
            return int(decimal.Decimal(str(value)))
        if t == "BOOLEAN":
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, float, decimal.Decimal)):
                return bool(value)
            return str(value).strip().lower() in ("true", "t", "1", "yes")
        if t == "DATE":
            d = parse_date(value)
            return d.isoformat() if d else None
        if t.startswith("TIMESTAMP"):
            ts = parse_ts(value)
            return iso_ts(ts) if ts else None
        if t in ("JSON", "JSONB"):
            if isinstance(value, (str, bytes)):
                try:
                    return clean(json.loads(value))
                except ValueError:
                    return value
            return clean(value)
    except (TypeError, ValueError, OverflowError, decimal.InvalidOperation):
        return None
    return clean(value)


def today_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).date().isoformat()


def now_iso() -> str:
    return iso_ts(dt.datetime.now(dt.timezone.utc))

"""Table contracts loaded from the shipped model copies (``app/backend/model/``, synced by ``scripts/sync_model.py``).

* ``model/warehouse.yml`` — reference / silver / gold tables (``serve: true`` ⇒ Lakebase synced table in the serving
  schema), the stock-status list, holding types, categories and the Lakebase app tables (``erpinv_app``).
* ``model/sources.yml``   — bronze: every landed ERP table (ER data model only).

The reader uses ``column_types()`` to coerce every tier's values to the same primitives, and the snapshot engine
uses ``tables()`` to create its tables, so Lakebase, the warehouse and the shipped snapshot answer identically.
"""
from __future__ import annotations

import functools
from dataclasses import dataclass, field
from typing import Any

import yaml

from backend.core.config import MODEL_DIR

# Fixed by contracts/api.md and contracts/SNAPSHOT_FACT_DESIGN.md §1 (instance → platform family, release, region).
SOURCE_SYSTEMS: tuple[str, ...] = ("JDE_APAC", "JDE_AMER", "JDE_EMEA", "ORA_INTL", "ORA_AMER", "SAP_S4")
SOURCE_INSTANCES: dict[str, dict[str, str]] = {
    "JDE_APAC": {"name": "JD Edwards APAC", "platform": "JDE_E1", "release": "9.2", "region": "APAC"},
    "JDE_AMER": {"name": "JD Edwards Americas 9.0", "platform": "JDE_E1", "release": "9.0", "region": "Americas"},
    "JDE_EMEA": {"name": "JD Edwards EMEA 9.1", "platform": "JDE_E1", "release": "9.1", "region": "EMEA"},
    "ORA_INTL": {"name": "Oracle International", "platform": "ORACLE_EBS", "release": "R12.2", "region": "EMEA"},
    "ORA_AMER": {"name": "Oracle Americas", "platform": "ORACLE_EBS", "release": "R12.2", "region": "Americas"},
    "SAP_S4": {"name": "SAP S/4HANA", "platform": "SAP_S4", "release": "2023", "region": "Global"},
}
PLATFORM_FAMILIES: dict[str, str] = {"JDE_E1": "JD Edwards EnterpriseOne", "ORACLE_EBS": "Oracle E-Business Suite R12",
                                     "SAP_S4": "SAP S/4HANA"}
LAKEBASE_APP_TABLES: tuple[str, ...] = ("nettable_rule", "rule_version", "rule_change_request", "app_admin", "audit_event")

_PG_TYPES = {"text": "STRING", "boolean": "BOOLEAN", "integer": "INT", "int": "INT", "bigint": "BIGINT",
             "bigserial": "BIGINT", "serial": "INT", "timestamptz": "TIMESTAMP", "timestamp": "TIMESTAMP",
             "jsonb": "JSON", "json": "JSON", "date": "DATE", "numeric": "DECIMAL"}


@dataclass(frozen=True)
class TableSpec:
    name: str
    layer: str                                    # bronze | silver | gold | lakebase
    columns: dict[str, str]                       # column → normalised type (ordered as in the contract)
    pk: tuple[str, ...]
    serve: bool = False
    desc: str = ""
    col_desc: dict[str, str] = field(default_factory=dict)
    family: str | None = None                     # bronze platform family (JDE_E1 | ORACLE_EBS | SAP_S4 | ALL)
    partition_by: tuple[str, ...] = ()
    raw_types: dict[str, str] = field(default_factory=dict)

    def has(self, column: str) -> bool:
        return column in self.columns


def _yaml(name: str) -> dict:
    with open(MODEL_DIR / name, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


@functools.lru_cache(maxsize=1)
def warehouse_model() -> dict:
    return _yaml("warehouse.yml")


@functools.lru_cache(maxsize=1)
def sources_model() -> dict:
    return _yaml("sources.yml")


def normalise_type(t: Any) -> str:
    raw = str(t).strip()
    low = raw.lower()
    if low in _PG_TYPES:
        return _PG_TYPES[low]
    return raw.upper()


def _columns(cols: list[dict]) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    types = {str(c["name"]): normalise_type(c["type"]) for c in cols}
    raw = {str(c["name"]): str(c["type"]) for c in cols}
    desc = {str(c["name"]): str(c.get("desc") or "") for c in cols}
    return types, desc, raw


@functools.lru_cache(maxsize=1)
def tables() -> dict[str, TableSpec]:
    """Reference / silver / gold tables of ``warehouse.yml`` (``columns_from`` resolved)."""
    wh = warehouse_model()
    raw_tables: dict[str, dict] = wh.get("tables") or {}
    out: dict[str, TableSpec] = {}
    for name, t in raw_tables.items():
        cols = t.get("columns")
        if cols is None and t.get("columns_from"):
            cols = raw_tables[t["columns_from"]]["columns"]
        types, desc, raw = _columns(cols or [])
        out[name] = TableSpec(name=name, layer=str(t.get("layer") or "gold"), columns=types,
                              pk=tuple(t.get("primary_key") or ()), serve=bool(t.get("serve")),
                              desc=str(t.get("desc") or ""), col_desc=desc,
                              partition_by=tuple(t.get("partition_by") or ()), raw_types=raw)
    return out


@functools.lru_cache(maxsize=1)
def bronze_tables() -> dict[str, TableSpec]:
    src = sources_model()
    landing = src.get("landing_columns") or []
    out: dict[str, TableSpec] = {}
    for name, t in (src.get("tables") or {}).items():
        cols = list(t.get("columns") or [])
        if not t.get("no_landing_columns"):
            cols = cols + list(landing)
        types, desc, raw = _columns(cols)
        out[name] = TableSpec(name=name, layer="bronze", columns=types, pk=(), serve=False,
                              desc=str(t.get("desc") or ""), col_desc=desc, family=str(t.get("family") or "ALL"),
                              raw_types=raw)
    return out


@functools.lru_cache(maxsize=1)
def app_tables() -> dict[str, TableSpec]:
    """Lakebase app-native tables (``lakebase_app_tables`` of warehouse.yml; DDL in lakebase_app.sql)."""
    out: dict[str, TableSpec] = {}
    for name, t in (warehouse_model().get("lakebase_app_tables") or {}).items():
        types, desc, raw = _columns(t.get("columns") or [])
        out[name] = TableSpec(name=name, layer="lakebase", columns=types, pk=tuple(t.get("primary_key") or ()),
                              serve=False, desc=str(t.get("desc") or ""), col_desc=desc, raw_types=raw)
    return out


def spec(table: str) -> TableSpec:
    try:
        return tables()[table]
    except KeyError:
        raise ValueError(f"unknown table {table!r} (not in model/warehouse.yml)") from None


def serving_tables() -> list[str]:
    return [n for n, s in tables().items() if s.serve]


@functools.lru_cache(maxsize=1)
def column_types() -> dict[str, str]:
    """Global column name → type over the warehouse + app contracts (names are type-consistent across tables)."""
    out: dict[str, str] = {}
    for spec_ in [*tables().values(), *app_tables().values()]:
        for c, t in spec_.columns.items():
            out.setdefault(c, t)
    return out


@functools.lru_cache(maxsize=1)
def stock_statuses() -> tuple[dict[str, Any], ...]:
    """``({stock_status, precedence, fact_column, label}, …)`` in precedence order."""
    rows = []
    for s in warehouse_model().get("stock_statuses") or []:
        rows.append({"stock_status": str(s["code"]), "precedence": int(s["precedence"]),
                     "fact_column": str(s["column"]), "label": str(s.get("label") or s["code"])})
    return tuple(sorted(rows, key=lambda r: r["precedence"]))


def status_codes() -> tuple[str, ...]:
    return tuple(s["stock_status"] for s in stock_statuses())


def status_precedence() -> dict[str, int]:
    return {s["stock_status"]: s["precedence"] for s in stock_statuses()}


def holding_types() -> tuple[str, ...]:
    return tuple(warehouse_model().get("holding_types") or ("CUSTOMER_CONSIGNMENT", "INTERNAL"))


def categories() -> tuple[str, ...]:
    return tuple(warehouse_model().get("inventory_categories") or ("FG", "RM", "WIP"))


def fact_columns() -> list[str]:
    return list(spec("fact_inventory_snapshot_daily").columns)

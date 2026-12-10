"""DDL rendered from the contracts (model/sources.yml for bronze, model/warehouse.yml for reference / silver / gold).

Tables are created once with the contract's columns, types and comments; primary-key columns are NOT NULL;
``partition_by`` is honoured; Change Data Feed is enabled on the tables synced to Lakebase in TRIGGERED mode.
An existing table whose columns differ from the contract raises (re-create it deliberately — never silently).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

# Lakebase sync policy (lakebase_setup.py): tables that change by a few rows per run sync incrementally (TRIGGERED,
# needs CDF); tables rewritten completely on every build sync as SNAPSHOT (faster when > 10 % of rows change).
TRIGGERED_SYNC = ("fact_inventory_snapshot_daily", "agg_inventory_daily", "snapshot_load_audit", "dq_check_result",
                  "ref_nettable_rule")


def load_yaml(path: Path) -> Any:
    import yaml

    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def warehouse_model(root: Path) -> dict:
    return load_yaml(Path(root) / "model" / "warehouse.yml")


def sources_model(root: Path) -> dict:
    return load_yaml(Path(root) / "model" / "sources.yml")


def table_columns(model: dict, table: str) -> list[dict]:
    spec = model["tables"][table]
    if "columns_from" in spec:
        return table_columns(model, spec["columns_from"])
    return list(spec["columns"])


def schema_for_layer(model: dict, layer: str, schemas: dict[str, str]) -> str:
    return schemas[layer]


def q(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def fq(catalog: str, schema: str, table: str) -> str:
    return f"{q(catalog)}.{q(schema)}.{q(table)}"


def _comment(text: str | None) -> str:
    return "'" + str(text or "").replace("\\", "\\\\").replace("'", "\\'") + "'"


def warehouse_tables(model: dict) -> list[str]:
    return [t for t, s in model["tables"].items() if s.get("layer") in ("silver", "gold")]


def warehouse_ddl(model: dict, catalog: str, schemas: dict[str, str], table: str) -> str:
    spec = model["tables"][table]
    schema = schemas[spec["layer"]]
    pk = set(spec.get("primary_key") or [])
    cols = []
    for c in table_columns(model, table):
        nn = " NOT NULL" if c["name"] in pk else ""
        cols.append(f"  {q(c['name'])} {str(c['type']).upper()}{nn} COMMENT {_comment(c.get('desc'))}")
    part = spec.get("partition_by")
    props = ["'delta.enableChangeDataFeed' = 'true'"] if table in TRIGGERED_SYNC else []
    desc = spec.get("desc") or f"{table} ({spec['layer']})"
    sql = (f"CREATE TABLE IF NOT EXISTS {fq(catalog, schema, table)} (\n" + ",\n".join(cols) + "\n) USING DELTA")
    if part:
        sql += f"\nPARTITIONED BY ({', '.join(q(p) for p in part)})"
    sql += f"\nCOMMENT {_comment(desc)}"
    if props:
        sql += f"\nTBLPROPERTIES ({', '.join(props)})"
    return sql


def bronze_ddl(sources: dict, catalog: str, schema: str, table: str) -> str:
    spec = sources["tables"][table]
    cols = [(c["name"], str(c["type"]).upper(), c.get("desc")) for c in spec["columns"]]
    if not spec.get("no_landing_columns"):
        cols += [(c["name"], str(c["type"]).upper(), c.get("desc")) for c in sources["landing_columns"]]
    part = "extract_date" if spec.get("no_landing_columns") else "_extract_date"
    body = ",\n".join(f"  {q(n)} {t} COMMENT {_comment(d)}" for n, t, d in cols)
    desc = spec.get("desc") or f"{table} ({spec['family']} extract)"
    return (f"CREATE TABLE IF NOT EXISTS {fq(catalog, schema, table)} (\n{body}\n) USING DELTA\n"
            f"PARTITIONED BY ({q(part)})\nCOMMENT {_comment(desc + ' — stored the way the ERP stores it')}")


def expected_columns_warehouse(model: dict, table: str) -> list[tuple[str, str]]:
    return [(c["name"], _norm_type(c["type"])) for c in table_columns(model, table)]


def expected_columns_bronze(sources: dict, table: str) -> list[tuple[str, str]]:
    spec = sources["tables"][table]
    cols = [(c["name"], _norm_type(c["type"])) for c in spec["columns"]]
    if not spec.get("no_landing_columns"):
        cols += [(c["name"], _norm_type(c["type"])) for c in sources["landing_columns"]]
    return cols


def _norm_type(t: str) -> str:
    s = str(t).upper().replace(" ", "")
    return {"INTEGER": "INT", "LONG": "BIGINT"}.get(s, s)


def ensure_table(engine, ddl: str, catalog: str, schema: str, table: str, expected: list[tuple[str, str]],
                 cdf: bool) -> str:
    """Create if missing; verify the columns of an existing table equal the contract. Returns 'created' / 'exists'."""
    rows = engine.execute(f"SHOW TABLES IN {q(catalog)}.{q(schema)} LIKE '{table}'")
    existed = any((r.get("tableName") or r.get("table_name")) == table for r in rows)
    engine.execute(ddl)
    name = fq(catalog, schema, table)
    have = []
    for r in engine.execute(f"DESCRIBE TABLE {name}"):
        col = r.get("col_name")
        if not col or col.startswith("#"):
            break
        have.append((col, _norm_type(r.get("data_type") or "")))
    if have != expected:
        raise RuntimeError(f"{name} exists with columns {have} but the contract says {expected} - "
                           "drop and re-create it deliberately (history would be lost)")
    if cdf:
        engine.execute(f"ALTER TABLE {name} SET TBLPROPERTIES ('delta.enableChangeDataFeed' = 'true')")
    return "exists" if existed else "created"

"""Static checks of the pipeline SQL against the contracts (no Spark needed):

* every silver / gold statement's final SELECT produces exactly the contract columns of its target, in DDL order
  (INSERT … SELECT maps by position);
* every bronze column the SQL references exists in model/sources.yml;
* windowed statements use REPLACE WHERE on snapshot_date; every placeholder resolves; DDL honours the contract.
"""
from __future__ import annotations

import re

import pytest

from src.pipeline import ddl, runner

FAMILY_FILES = ["silver_position_jde.sql", "silver_position_oracle.sql", "silver_position_sap.sql"]
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def strip_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def _scan(sql: str):
    """Yield (index, char, depth) outside string literals."""
    depth, i, n = 0, 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            j = i + 1
            while j < n and not (sql[j] == "'" and sql[j - 1] != "\\"):
                j += 1
            i = j + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        yield i, ch, depth
        i += 1


def top_level_keyword_positions(sql: str, word: str) -> list[int]:
    out = []
    depth_at = {}
    for i, _ch, d in _scan(sql):
        depth_at[i] = d
    for m in re.finditer(rf"\b{word}\b", sql, flags=re.IGNORECASE):
        if depth_at.get(m.start(), -1) == 0:
            out.append(m.start())
    return out


def final_select_columns(sql: str) -> list[str]:
    sql = strip_comments(sql)
    sel = top_level_keyword_positions(sql, "SELECT")[-1]
    frm = [p for p in top_level_keyword_positions(sql, "FROM") if p > sel][0]
    body = sql[sel + len("SELECT"):frm]
    items, cur, depth = [], [], 0
    for _i, ch, d in _scan(body):
        if ch == "," and d == 0:
            items.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    items.append("".join(cur))
    cols = []
    for it in items:
        it = it.strip()
        m = re.search(r"\bAS\s+`?([A-Za-z_][A-Za-z0-9_]*)`?\s*$", it, flags=re.IGNORECASE)
        cols.append(m.group(1) if m else it.split(".")[-1].strip("` "))
    return cols


def statement_targets():
    out = [(f, ("silver", "inv_position_daily")) for f in FAMILY_FILES]
    out += [(f, runner.TARGET[f]) for f, _w in runner.STEPS if f != "10_silver_inv_position_daily.sql"]
    return out


@pytest.mark.parametrize("fname,target", statement_targets())
def test_final_select_produces_contract_columns(root, fname, target):
    model = ddl.warehouse_model(root)
    sql = runner.read_sql(fname)
    want = [c["name"] for c in ddl.table_columns(model, target[1])]
    assert final_select_columns(sql) == want


def test_union_statement_includes_each_family_once():
    sql = (runner.SQL_DIR / "10_silver_inv_position_daily.sql").read_text()
    for f in FAMILY_FILES:
        assert sql.count("{{include " + f + "}}") == 1
    assert "REPLACE WHERE snapshot_date BETWEEN :start AND :end" in sql


def _bronze_aliases(sql: str) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for m in re.finditer(r"\$\{bronze\}\.(\w+)\s+(?:AS\s+)?(\w+)", sql, flags=re.IGNORECASE):
        table, alias = m.group(1), m.group(2)
        assert aliases.get(alias, table) == table, f"alias {alias} reused for {aliases.get(alias)} and {table}"
        aliases[alias] = table
    return aliases


def sql_files():
    return sorted(p.name for p in runner.SQL_DIR.glob("*.sql"))


@pytest.mark.parametrize("fname", sql_files())
def test_bronze_columns_exist_in_sources(root, fname):
    src = ddl.sources_model(root)
    sql = strip_comments(runner.read_sql(fname))
    aliases = _bronze_aliases(sql)
    for t in aliases.values():
        assert t in src["tables"], f"{fname}: unknown bronze table {t}"
    unknown = []
    for m in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\b", sql):
        alias, col = m.group(1), m.group(2)
        if alias in aliases:
            cols = {c for c, _t in ddl.expected_columns_bronze(src, aliases[alias])}
            if col not in cols:
                unknown.append(f"{alias}.{col} ({aliases[alias]})")
    assert not unknown, f"{fname}: columns not in model/sources.yml: {sorted(set(unknown))}"


def test_every_bronze_join_is_on_the_effective_extract():
    for f in FAMILY_FILES:
        sql = strip_comments(runner.read_sql(f))
        for alias, table in _bronze_aliases(sql).items():
            if table == "extract_manifest":          # the manifest is what decides the effective extract
                continue
            joined = re.search(rf"{alias}\._extract_date\s*=\s*\w+\.(effective_extract_date|_extract_date)", sql)
            assert joined, f"{f}: bronze alias {alias} is not pinned to the effective extract"


def test_render_resolves_every_placeholder(root):
    subs = runner.substitutions("cat", {"bronze": "b", "silver": "s", "gold": "g", "serving": "v"}, root)
    assert subs["n_tables_JDE_E1"] == "10" and subs["n_tables_ORACLE_EBS"] == "11" and subs["n_tables_SAP_S4"] == "14"
    for f, windowed in runner.STEPS:
        sql = runner.render(f, subs)
        assert "${" not in sql and "{{include" not in sql
        if windowed:
            assert re.search(r"REPLACE WHERE snapshot_date BETWEEN :start AND :end", sql), f
        else:
            assert sql.lstrip().split("\n", 1)[0].startswith("--") and "INSERT OVERWRITE" in sql, f


def test_windowed_writes_cover_the_partitioned_tables(root):
    model = ddl.warehouse_model(root)
    windowed = {runner.TARGET[f][1] for f, w in runner.STEPS if w}
    for t, spec in model["tables"].items():
        if spec.get("partition_by") == ["snapshot_date"]:
            assert t in windowed or t == "inv_position_latest", t


def test_bind_and_chunks():
    import datetime as dt

    sql = "SELECT :start, :end FROM t WHERE x = :run_idx"
    assert set(runner.bind(sql, {"start": 1, "end": 2, "run_id": "r"})) == {"start", "end"}
    assert runner.bind("SELECT 1", {"start": 1}) is None
    ch = runner.chunks(dt.date(2026, 9, 11), dt.date(2026, 12, 9), 31)
    assert ch[0] == (dt.date(2026, 9, 11), dt.date(2026, 10, 11)) and ch[-1][1] == dt.date(2026, 12, 9)
    assert sum((b - a).days + 1 for a, b in ch) == 90


def test_ddl_follows_contract(root):
    model = ddl.warehouse_model(root)
    schemas = {"bronze": "b", "silver": "s", "gold": "g", "serving": "v"}
    for t in ddl.warehouse_tables(model):
        sql = ddl.warehouse_ddl(model, "cat", schemas, t)
        spec = model["tables"][t]
        for pk in spec.get("primary_key") or []:
            assert re.search(rf"`{pk}` \S+ NOT NULL", sql), (t, pk)
        if spec.get("partition_by"):
            assert "PARTITIONED BY (`snapshot_date`)" in sql
        assert ("enableChangeDataFeed" in sql) == (t in ddl.TRIGGERED_SYNC)
    src = ddl.sources_model(root)
    for t in src["tables"]:
        sql = ddl.bronze_ddl(src, "cat", "b", t)
        assert ("PARTITIONED BY (`extract_date`)" if t == "extract_manifest" else "PARTITIONED BY (`_extract_date`)") in sql
    for t in ddl.TRIGGERED_SYNC:
        assert model["tables"][t].get("serve") is True


def test_parser_sanity():
    cols = final_select_columns("WITH a AS (SELECT 1 AS z FROM q) SELECT x.a AS one, f(b, c) AS two, t.three FROM a")
    assert cols == ["one", "two", "three"]

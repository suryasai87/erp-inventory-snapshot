"""The portable SQL dialect layer: every read is written ONCE and runs on Postgres (Lakebase serving), Databricks SQL
(the warehouse) and SQLite (the shipped-snapshot engine).

Template rules (enforced by ``render``):

* table references are ``{table_name}`` — rendered per tier as ``"<serving_schema>"."t"`` (Postgres),
  `` `catalog`.`gold`.`t` `` (Databricks SQL) or ``"t"`` (SQLite);
* parameters are ``:name`` — Postgres gets ``%(name)s``, Databricks SQL and SQLite keep ``:name``; values are
  always bound, never interpolated. Lists are expanded by ``Where.in_`` into ``:w3_0, :w3_1`` …;
* the common subset only: ``SUM/COUNT(DISTINCT)/MAX/COALESCE/CASE``, ``LOWER(x) LIKE :p ESCAPE '!'``,
  ``||`` concatenation, ``ORDER BY … NULLS LAST``, ``LIMIT n OFFSET m`` (inlined validated ints), scalar
  sub-queries; no casts, no ``::``, no date arithmetic in SQL (bounds are computed in Python).

Identifiers in templates are code-controlled; user input only ever reaches SQL as a bound parameter. Sort columns
come from a whitelist (``order_by``).
"""
from __future__ import annotations

import datetime as dt
import decimal
import re
from typing import Any, Callable, Iterable, Literal

Dialect = Literal["postgres", "databricks", "sqlite"]

_TABLE_RE = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
_PARAM_RE = re.compile(r"(?<![:\w]):([A-Za-z_][A-Za-z0-9_]*)")
_EXPR_RE = re.compile(r"^[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)?$")
LIKE_ESCAPE = "!"


class SqlError(ValueError):
    """A programming error in a query template (unknown table, missing parameter, unsafe expression)."""


def _check_expr(expr: str) -> str:
    if not _EXPR_RE.match(expr):
        raise SqlError(f"unsafe SQL expression {expr!r} (only [alias.]column identifiers are allowed)")
    return expr


def like_pattern(text: str) -> str:
    """Case-insensitive substring pattern with ``!`` as the escape character (portable across the three engines)."""
    t = text.strip().lower()
    for ch in (LIKE_ESCAPE, "%", "_"):
        t = t.replace(ch, LIKE_ESCAPE + ch)
    return f"%{t}%"


class Where:
    """Builds a parameterised ``WHERE`` clause. Column expressions are code-controlled and validated."""

    def __init__(self, ns: str = "w") -> None:
        self.ns = ns
        self.parts: list[str] = []
        self.params: dict[str, Any] = {}
        self._n = 0

    def _name(self) -> str:
        self._n += 1
        return f"{self.ns}{self._n}"

    def eq(self, expr: str, value: Any) -> "Where":
        n = self._name()
        self.parts.append(f"{_check_expr(expr)} = :{n}")
        self.params[n] = value
        return self

    def cmp(self, expr: str, op: str, value: Any) -> "Where":
        if op not in ("=", "<>", "<", "<=", ">", ">="):
            raise SqlError(f"operator {op!r} not allowed")
        n = self._name()
        self.parts.append(f"{_check_expr(expr)} {op} :{n}")
        self.params[n] = value
        return self

    def in_(self, expr: str, values: Iterable[Any]) -> "Where":
        vals = list(values)
        _check_expr(expr)
        if not vals:
            self.parts.append("1 = 0")
            return self
        base = self._name()
        names = []
        for i, v in enumerate(vals):
            names.append(f"{base}_{i}")
            self.params[f"{base}_{i}"] = v
        self.parts.append(f"{expr} IN ({', '.join(':' + n for n in names)})")
        return self

    def like_any(self, exprs: Iterable[str], text: str) -> "Where":
        """``(LOWER(a) LIKE :p ESCAPE '!' OR LOWER(b) LIKE :p ESCAPE '!' …)`` — case-insensitive substring."""
        n = self._name()
        self.params[n] = like_pattern(text)
        ors = [f"LOWER({_check_expr(e)}) LIKE :{n} ESCAPE '{LIKE_ESCAPE}'" for e in exprs]
        self.parts.append("(" + " OR ".join(ors) + ")")
        return self

    def match_key_or_text(self, key_expr: str, text_exprs: Iterable[str], value: str) -> "Where":
        """Exact key match OR case-insensitive substring on the text columns (``customer=`` / ``item=`` filters)."""
        k, p = self._name(), self._name()
        self.params[k] = value.strip()
        self.params[p] = like_pattern(value)
        ors = [f"{_check_expr(key_expr)} = :{k}"] + [
            f"LOWER({_check_expr(e)}) LIKE :{p} ESCAPE '{LIKE_ESCAPE}'" for e in text_exprs]
        self.parts.append("(" + " OR ".join(ors) + ")")
        return self

    def raw(self, text: str, **params: Any) -> "Where":
        """A code-controlled predicate (literal strings only, e.g. ``f.holding_type <> 'INTERNAL'``)."""
        self.parts.append(text)
        self.params.update(params)
        return self

    def sql(self, keyword: str = "WHERE") -> str:
        return f" {keyword} " + " AND ".join(self.parts) if self.parts else ""

    def and_sql(self) -> str:
        return (" AND " + " AND ".join(self.parts)) if self.parts else ""


def order_by(sort: str, direction: str, whitelist: dict[str, str], tiebreak: Iterable[str]) -> str:
    """``ORDER BY <whitelisted expr> ASC|DESC NULLS LAST, <tiebreak…>`` — ``sort`` must be a whitelist key."""
    if sort not in whitelist:
        raise SqlError(f"sort column {sort!r} is not allowed")
    d = direction.lower()
    if d not in ("asc", "desc"):
        raise SqlError(f"sort direction {direction!r} is not allowed")
    parts = [f"{_check_expr(whitelist[sort])} {d.upper()} NULLS LAST"]
    parts += [f"{_check_expr(t)} ASC" for t in tiebreak if t != whitelist[sort]]
    return " ORDER BY " + ", ".join(parts)


def limit_offset(limit: int, offset: int = 0) -> str:
    limit, offset = int(limit), int(offset)
    if limit < 0 or offset < 0:
        raise SqlError("negative LIMIT/OFFSET")
    return f" LIMIT {limit}" + (f" OFFSET {offset}" if offset else "")


def _value(dialect: Dialect, v: Any) -> Any:
    if dialect == "sqlite":
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, dt.datetime):
            return v.isoformat()
        if isinstance(v, dt.date):
            return v.isoformat()
        if isinstance(v, decimal.Decimal):
            return float(v)
        return v
    if isinstance(v, (list, tuple, set, dict)):
        raise SqlError("collection parameters must be expanded (Where.in_)")
    return v


def render(text: str, params: dict[str, Any] | None, dialect: Dialect,
           table_ref: Callable[[str], str]) -> tuple[str, dict[str, Any]]:
    """Template → (statement, bound params) for one dialect. Raises SqlError on any template/param mismatch."""
    params = dict(params or {})
    used = set(_PARAM_RE.findall(text))
    missing = used - set(params)
    if missing:
        raise SqlError(f"missing parameter(s) {sorted(missing)}")
    extra = set(params) - used
    if extra:
        raise SqlError(f"unused parameter(s) {sorted(extra)}")
    if dialect == "postgres":
        text = text.replace("%", "%%")          # psycopg: a literal % must be doubled

    def table(m: re.Match) -> str:
        return table_ref(m.group(1))

    out = _TABLE_RE.sub(table, text)
    if dialect == "postgres":
        out = _PARAM_RE.sub(lambda m: f"%({m.group(1)})s", out)
    return out, {k: _value(dialect, v) for k, v in params.items()}


def tables_in(text: str) -> list[str]:
    return sorted(set(_TABLE_RE.findall(text)))

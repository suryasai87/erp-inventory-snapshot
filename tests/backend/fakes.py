"""Fakes that behave like the real services (no network):

* ``FakeStatementExecution`` — the SQL warehouse's Statement Execution API: it runs the app's Databricks SQL on an
  SQLite copy of the fixture (backticked ``catalog.schema.table`` → the table; typed named parameters), and answers
  like the real API: ``status.state``, ``manifest.schema.columns[].type_name`` and ``result.data_array`` of
  **strings** (numbers as text, booleans ``"true"``/``"false"``). Modes: ``up`` / ``down`` (connection error) /
  ``missing`` (TABLE_OR_VIEW_NOT_FOUND).
* ``FakeApiClient`` — Jobs API ``run-now`` (honours the idempotency token) and ``runs/list``.
* ``FakeUsers`` — SCIM ``users.list`` with ``co`` / ``eq`` filters.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from types import SimpleNamespace
from typing import Any

from databricks.sdk.service.sql import ColumnInfoTypeName, StatementState

_BACKTICK_TABLE = re.compile(r"`[^`]+`\.`[^`]+`\.`([^`]+)`")


class FakeStatementExecution:
    def __init__(self, db: sqlite3.Connection, column_types: dict[str, str]) -> None:
        self.db = db
        self.types = column_types
        self.mode = "up"
        self.statements: list[str] = []
        self._lock = threading.Lock()

    @staticmethod
    def to_sqlite(statement: str) -> str:
        return _BACKTICK_TABLE.sub(lambda m: f'"{m.group(1)}"', statement).replace("`", '"')

    @staticmethod
    def _param(p) -> Any:
        if p.value is None:
            return None
        t = (p.type or "STRING").upper()
        if t == "BOOLEAN":
            return 1 if p.value == "true" else 0
        if t in ("BIGINT", "INT"):
            return int(p.value)
        if t == "DOUBLE":
            return float(p.value)
        return p.value           # STRING, DATE (ISO text, like the SQLite copy), TIMESTAMP

    def _type(self, name: str, values: list[Any]) -> ColumnInfoTypeName:
        t = self.types.get(name, "")
        if t.startswith("DECIMAL"):
            return ColumnInfoTypeName.DECIMAL
        mapped = {"STRING": ColumnInfoTypeName.STRING, "DATE": ColumnInfoTypeName.DATE,
                  "TIMESTAMP": ColumnInfoTypeName.TIMESTAMP, "BOOLEAN": ColumnInfoTypeName.BOOLEAN,
                  "INT": ColumnInfoTypeName.INT, "BIGINT": ColumnInfoTypeName.LONG, "DOUBLE": ColumnInfoTypeName.DOUBLE}
        if t in mapped:
            return mapped[t]
        sample = next((v for v in values if v is not None), None)
        if isinstance(sample, int):
            return ColumnInfoTypeName.LONG
        if isinstance(sample, float):
            return ColumnInfoTypeName.DECIMAL
        return ColumnInfoTypeName.STRING

    @staticmethod
    def _text(v: Any, t: ColumnInfoTypeName) -> str | None:
        if v is None:
            return None
        if t == ColumnInfoTypeName.BOOLEAN:
            return "true" if v else "false"
        return str(v)

    def execute_statement(self, warehouse_id: str, statement: str, parameters=None, wait_timeout: str = "",
                          on_wait_timeout=None, format=None, disposition=None, **_: Any):  # noqa: A002
        assert warehouse_id, "warehouse_id is required"
        secs = int(str(wait_timeout).rstrip("s") or "0")
        assert 5 <= secs <= 50, f"wait_timeout must be 5–50 s (got {wait_timeout})"
        self.statements.append(statement)
        if self.mode == "down":
            raise ConnectionError("warehouse unreachable (test outage)")
        if self.mode == "missing":
            return SimpleNamespace(statement_id="s-missing", status=SimpleNamespace(
                state=StatementState.FAILED, error=SimpleNamespace(
                    message="[TABLE_OR_VIEW_NOT_FOUND] The table or view cannot be found (test)")), manifest=None,
                result=None)
        params = {p.name: self._param(p) for p in (parameters or [])}
        with self._lock:
            cur = self.db.execute(self.to_sqlite(statement), params)
            names = [d[0] for d in (cur.description or [])]
            rows = cur.fetchall()
        types = [self._type(n, [r[i] for r in rows]) for i, n in enumerate(names)]
        data = [[self._text(v, types[i]) for i, v in enumerate(r)] for r in rows]
        return SimpleNamespace(
            statement_id="s-ok", status=SimpleNamespace(state=StatementState.SUCCEEDED, error=None),
            manifest=SimpleNamespace(schema=SimpleNamespace(columns=[SimpleNamespace(name=n, type_name=t)
                                                                      for n, t in zip(names, types)])),
            result=SimpleNamespace(data_array=data, next_chunk_index=None))

    def get_statement(self, statement_id: str):  # pragma: no cover — every fake statement finishes inline
        raise AssertionError("not expected")

    def cancel_execution(self, statement_id: str) -> None:  # pragma: no cover
        return None


class FakeApiClient:
    """Jobs API: run-now (idempotent on the token) and runs/list; everything else raises like an unreachable API."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.runs: dict[str, int] = {}
        self.active: list[dict] = []
        self.fail_jobs = False

    def do(self, method: str, path: str = "", body: Any = None, query: Any = None, headers: Any = None, **_: Any):
        self.calls.append((method, path, body if body is not None else query))
        if self.fail_jobs and "/jobs/" in path:
            raise ConnectionError("jobs API unreachable (test)")
        if path == "/api/2.2/jobs/run-now":
            token = body.get("idempotency_token")
            if token not in self.runs:
                self.runs[token] = 9001 + len(self.runs)
            return {"run_id": self.runs[token], "number_in_job": 1}
        if path == "/api/2.2/jobs/runs/list":
            if (query or {}).get("active_only") == "true":
                return {"runs": list(self.active)}
            return {"runs": [{"run_id": 77, "run_page_url": "https://example.cloud.databricks.com/jobs/222/runs/77",
                              "state": {"life_cycle_state": "TERMINATED", "result_state": "SUCCESS"},
                              "status": {"state": "TERMINATED", "termination_details": {"code": "SUCCESS"}},
                              "start_time": 1765260000000, "end_time": 1765260900000,
                              "job_parameters": [{"name": "snapshot_date", "default": "", "value": "2026-12-09"},
                                                 {"name": "skip_landing", "default": "false", "value": "true"}]}]}
        raise ConnectionError(f"offline test: {method} {path}")


class FakeUsers:
    def __init__(self, known: list[str]) -> None:
        self.known = known
        self.filters: list[str] = []

    def list(self, filter: str = "", attributes: str = "", count: int = 20):  # noqa: A002 — SDK signature
        self.filters.append(filter)
        m = re.search(r'"([^"]*)"', filter)
        term = (m.group(1) if m else "").lower()
        exact = " eq " in filter
        for email in self.known:
            if (email == term) if exact else (term in email):
                yield SimpleNamespace(user_name=email, display_name=email.split("@")[0].replace(".", " ").title())


class FakeWorkspace:
    def __init__(self, statement_execution: FakeStatementExecution | None) -> None:
        self.api_client = FakeApiClient()
        self.users = FakeUsers(["deployer@example.com", "bootstrap@example.com", "ana.lead@example.com",
                                "omar.planner@example.com"])
        self.statement_execution = statement_execution
        self.config = SimpleNamespace(host="https://example.cloud.databricks.com")
        self.current_user = SimpleNamespace(me=lambda: SimpleNamespace(user_name="deployer@example.com"))
        self.postgres = SimpleNamespace()

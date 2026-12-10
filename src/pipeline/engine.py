"""One SQL interface for both places the pipeline runs:

* ``SparkEngine`` — inside a serverless ``spark_python_task`` (the active Spark Connect session);
* ``WarehouseEngine`` — from a laptop or a Spark-free task, through the Statement Execution API on a SQL warehouse.

Both accept named parameter markers (``:start``, ``:end``, ``:run_id``) and run with the session time zone UTC, so
TIMESTAMP → DATE conversions are platform-independent.
"""
from __future__ import annotations

import datetime as dt
import time
from decimal import Decimal
from typing import Any


class SqlError(RuntimeError):
    def __init__(self, message: str, statement: str = ""):
        super().__init__(message)
        self.statement = statement


def _is_transient(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(s in text for s in ("timeout", "timed out", "temporarily", "429", "too many requests", "503", "502",
                                   "504", "connection reset", "connection aborted", "unavailable", "deadline"))


def retry(fn, attempts: int = 5, base_s: float = 2.0, what: str = "call"):
    for i in range(attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - classified
            if i == attempts - 1 or not _is_transient(exc):
                raise
            wait = base_s * (2 ** i)
            print(f"[warn] {what} failed ({type(exc).__name__}: {str(exc)[:160]}); retry in {wait:.0f}s", flush=True)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def active_spark():
    """The active Spark session inside a Databricks job, else None (never creates one)."""
    try:
        from pyspark.sql import SparkSession
    except Exception:  # noqa: BLE001 - pyspark is absent on a laptop
        return None
    try:
        return SparkSession.getActiveSession()
    except Exception:  # noqa: BLE001
        return None


class SparkEngine:
    name = "spark"

    def __init__(self, spark):
        self.spark = spark
        self.spark.conf.set("spark.sql.session.timeZone", "UTC")

    def execute(self, statement: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        try:
            df = self.spark.sql(statement, args=params) if params else self.spark.sql(statement)
            return [r.asDict() for r in df.collect()]
        except Exception as exc:  # noqa: BLE001 - re-raised with the statement
            raise SqlError(f"{type(exc).__name__}: {str(exc)[:2000]}", statement) from exc


class WarehouseEngine:
    """Statement Execution API: wait_timeout 50 s (the API maximum), then poll; INLINE JSON_ARRAY + chunk fetch."""

    name = "warehouse"
    TERMINAL = {"SUCCEEDED", "FAILED", "CANCELED", "CLOSED"}

    def __init__(self, w, warehouse_id: str, timeout_s: float = 3600.0):
        if not warehouse_id:
            raise ValueError("WarehouseEngine needs a warehouse id")
        self.w = w
        self.warehouse_id = warehouse_id
        self.timeout_s = timeout_s

    @staticmethod
    def _param(name: str, value: Any) -> dict[str, Any]:
        if isinstance(value, bool):
            return {"name": name, "value": "true" if value else "false", "type": "BOOLEAN"}
        if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
            return {"name": name, "value": value.isoformat(), "type": "DATE"}
        if isinstance(value, int):
            return {"name": name, "value": str(value), "type": "BIGINT"}
        return {"name": name, "value": str(value), "type": "STRING"}

    def _do(self, method: str, path: str, body: dict | None = None) -> dict:
        return retry(lambda: self.w.api_client.do(method, path, body=body) or {}, what=f"{method} {path}")

    def execute(self, statement: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        body: dict[str, Any] = {"statement": statement, "warehouse_id": self.warehouse_id, "wait_timeout": "50s",
                                "on_wait_timeout": "CONTINUE", "format": "JSON_ARRAY", "disposition": "INLINE"}
        if params:
            body["parameters"] = [self._param(k, v) for k, v in params.items()]
        resp = self._do("POST", "/api/2.0/sql/statements", body)
        sid = resp.get("statement_id")
        deadline = time.monotonic() + self.timeout_s
        while (resp.get("status") or {}).get("state") not in self.TERMINAL:
            if time.monotonic() > deadline:
                self._do("POST", f"/api/2.0/sql/statements/{sid}/cancel")
                raise SqlError(f"statement timed out after {self.timeout_s:.0f}s", statement)
            time.sleep(2.0)
            resp = self._do("GET", f"/api/2.0/sql/statements/{sid}")
        status = resp.get("status") or {}
        if status.get("state") != "SUCCEEDED":
            err = status.get("error") or {}
            raise SqlError(f"{status.get('state')}: {err.get('error_code', '')} {err.get('message', '')}".strip(),
                           statement)
        manifest = resp.get("manifest") or {}
        cols = [(c.get("name"), (c.get("type_name") or "").upper())
                for c in ((manifest.get("schema") or {}).get("columns") or [])]
        raw = list(((resp.get("result") or {}).get("data_array")) or [])
        nxt = (resp.get("result") or {}).get("next_chunk_index")
        while nxt is not None:
            chunk = self._do("GET", f"/api/2.0/sql/statements/{sid}/result/chunks/{nxt}")
            raw.extend(chunk.get("data_array") or [])
            nxt = chunk.get("next_chunk_index")
        return [{name: _convert(v, typ) for (name, typ), v in zip(cols, row)} for row in raw]


def _convert(value: Any, type_name: str) -> Any:
    if value is None:
        return None
    t = type_name.upper()
    if t in {"BYTE", "SHORT", "INT", "INTEGER", "LONG", "BIGINT", "TINYINT", "SMALLINT"}:
        return int(value)
    if t == "DECIMAL":
        return Decimal(value)
    if t in {"FLOAT", "DOUBLE"}:
        return float(value)
    if t == "BOOLEAN":
        return str(value).lower() == "true"
    if t == "DATE":
        return dt.date.fromisoformat(value)
    return value


def make_engine(profile: str | None = None, warehouse_id: str | None = None, prefer_spark: bool = True):
    """Spark when running inside a job (and preferred), else the warehouse through the SDK."""
    spark = active_spark() if prefer_spark else None
    if spark is not None:
        return SparkEngine(spark)
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient(profile=profile) if profile else WorkspaceClient()
    return WarehouseEngine(w, warehouse_id or "")

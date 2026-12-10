"""Shared plumbing for the setup / daily task entrypoints (src/setup/*.py).

Every entrypoint runs in two places with the same code path:
  * a serverless ``spark_python_task`` (``--root ${workspace.file_path}``; default ``WorkspaceClient()`` auth = the
    job's run-as identity), and
  * a laptop (``--profile DEFAULT --warehouse-id …``; SQL through the warehouse).
Entrypoints never call ``sys.exit(0)`` (serverless marks it FAILED) — they return, or raise on error.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

DEFAULTS = {
    "bronze_schema": "erp_inv_bronze",
    "silver_schema": "erp_inv_silver",
    "gold_schema": "erp_inv_gold",
    "serving_schema": "erp_inv_serving",
    "app_schema": "erpinv_app",
    "lakebase_project": "erp-inventory-snapshot",
    "app_name": "erp-inventory-snapshot",
}
PG_DATABASE = "databricks_postgres"
BRANCH_ID = "production"


def bootstrap_root(argv: Sequence[str] | None = None) -> Path:
    """Put the bundle root (``--root``) on sys.path so ``src.*`` imports work in a spark_python_task."""
    argv = list(sys.argv if argv is None else argv)
    root = None
    for i, a in enumerate(argv):
        if a == "--root" and i + 1 < len(argv):
            root = argv[i + 1]
        elif a.startswith("--root="):
            root = a.split("=", 1)[1]
    if not root:
        try:
            root = str(Path(__file__).resolve().parents[2])
        except NameError:  # pragma: no cover - exec'd without a file
            root = str(Path.cwd())
    if root not in sys.path:
        sys.path.insert(0, root)
    return Path(root)


def parser(description: str) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--root", default=None, help="bundle root (${workspace.file_path}); default = repo root")
    ap.add_argument("--catalog", required=True)
    for k in ("bronze_schema", "silver_schema", "gold_schema", "serving_schema", "app_schema", "lakebase_project",
              "app_name"):
        ap.add_argument("--" + k.replace("_", "-"), default=DEFAULTS[k])
    ap.add_argument("--warehouse-id", default=None, help="SQL warehouse (laptop runs and REST tasks)")
    ap.add_argument("--profile", default=None, help="CLI profile for laptop runs (unset inside jobs)")
    return ap


def parse(ap: argparse.ArgumentParser, argv: Sequence[str] | None = None) -> argparse.Namespace:
    args, unknown = ap.parse_known_args(argv)
    if unknown:
        log("info", f"ignoring unknown arguments: {' '.join(unknown)}")
    args.root = Path(args.root) if args.root else bootstrap_root([])
    return args


def schemas(args) -> dict[str, str]:
    return {"bronze": args.bronze_schema, "silver": args.silver_schema, "gold": args.gold_schema,
            "serving": args.serving_schema}


def parse_date(value: str | None) -> dt.date | None:
    if value is None:
        return None
    v = str(value).strip()
    if not v:
        return None
    return dt.date.fromisoformat(v[:10])


def resolve_snapshot_date(snapshot_date: str | None, run_date: str | None) -> dt.date:
    """Daily job: explicit ``snapshot_date`` wins; empty ⇒ the run's start date (UTC); else today UTC."""
    return parse_date(snapshot_date) or parse_date(run_date) or dt.datetime.now(dt.timezone.utc).date()


def as_bool(value: Any) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "y")


# ----------------------------------------------------------------------------------------------- output
def log(tag: str, msg: str) -> None:
    print(f"[{tag}] {msg}", flush=True)


def print_table(headers: Sequence[str], rows: Iterable[Sequence[Any]], title: str | None = None) -> str:
    rows = [["" if v is None else str(v) for v in r] for r in rows]
    widths = [len(h) for h in headers]
    for r in rows:
        for i, v in enumerate(r):
            widths[i] = max(widths[i], len(v))
    line = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    out = [title] if title else []
    out += [line, "| " + " | ".join(h.ljust(widths[i]) for i, h in enumerate(headers)) + " |", line]
    out += ["| " + " | ".join(v.ljust(widths[i]) for i, v in enumerate(r)) + " |" for r in rows]
    out.append(line)
    text = "\n".join(out)
    print(text, flush=True)
    return text


def sql_lit(value: Any) -> str:
    """Spark SQL literal for STRING / BOOLEAN / numbers / dates / NULL."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, dt.datetime):
        return f"TIMESTAMP'{value.isoformat()}'"
    if isinstance(value, dt.date):
        return f"DATE'{value.isoformat()}'"
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


# ----------------------------------------------------------------------------------------------- workspace
def workspace_client(profile: str | None = None):
    from databricks.sdk import WorkspaceClient

    return WorkspaceClient(profile=profile) if profile else WorkspaceClient()


def is_not_found(exc: BaseException) -> bool:
    text = str(exc)
    return type(exc).__name__ in {"NotFound", "ResourceDoesNotExist"} or "does not exist" in text.lower() \
        or "RESOURCE_DOES_NOT_EXIST" in text or "NOT_FOUND" in text


def is_transient(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(s in text for s in ("timeout", "timed out", "temporarily", "429", "too many requests", "503",
                                   "502", "504", "connection reset", "connection aborted", "unavailable",
                                   "resource_exhausted", "deadline"))


def retry(fn: Callable[[], Any], attempts: int = 5, base_s: float = 2.0, what: str = "call",
          retry_if: Callable[[BaseException], bool] = is_transient) -> Any:
    for i in range(attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - classified below
            if i == attempts - 1 or not retry_if(exc):
                raise
            wait = base_s * (2 ** i)
            log("warn", f"{what} failed ({type(exc).__name__}: {str(exc)[:160]}); retry in {wait:.0f}s")
            time.sleep(wait)
    raise RuntimeError("unreachable")


def api(w, method: str, path: str, body: dict | None = None, query: dict | None = None) -> dict:
    return w.api_client.do(method, path, query=query, body=body) or {}


# ----------------------------------------------------------------------------------------------- Lakebase
def endpoint_for(w, project: str) -> dict[str, Any]:
    eps = api(w, "GET", f"/api/2.0/postgres/projects/{project}/branches/{BRANCH_ID}/endpoints").get("endpoints") or []
    rw = [e for e in eps if ((e.get("status") or {}).get("endpoint_type") or (e.get("spec") or {}).get("endpoint_type")
                             or "").endswith("READ_WRITE")] or eps
    if not rw:
        raise RuntimeError(f"projects/{project}/branches/{BRANCH_ID} has no endpoint")
    return rw[0]


def resolve_hostaddr(host: str) -> str | None:
    """macOS getaddrinfo can fail on long Lakebase host names — fall back to ``dig`` for a hostaddr."""
    try:
        socket.getaddrinfo(host, 5432)
        return None
    except socket.gaierror:
        pass
    dig = shutil.which("dig")
    if not dig:
        return None
    out = subprocess.run([dig, "+short", host], capture_output=True, text=True, timeout=15).stdout.split()
    ips = [x for x in out if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", x)]
    return ips[-1] if ips else None


def pg_connect(w, project: str, attempts: int = 6):
    """psycopg connection to databricks_postgres as the caller (OAuth token), with retry for scale-to-zero wake-ups
    and laptop VPN / IP-ACL flaps."""
    import psycopg

    ep = endpoint_for(w, project)
    host = ((ep.get("status") or {}).get("hosts") or {}).get("host")
    if not host:
        raise RuntimeError(f"endpoint {ep.get('name')} has no host yet")
    user = w.current_user.me().user_name

    def connect():
        token = api(w, "POST", "/api/2.0/postgres/credentials", body={"endpoint": ep["name"]})["token"]
        kw: dict[str, Any] = dict(host=host, dbname=PG_DATABASE, user=user, password=token, sslmode="require",
                                  connect_timeout=20, autocommit=True)
        addr = resolve_hostaddr(host)
        if addr:
            kw["hostaddr"] = addr
        return psycopg.connect(**kw)

    def transient(exc: BaseException) -> bool:
        text = str(exc).lower()
        return is_transient(exc) or "could not connect" in text or "connection" in text or "ssl" in text \
            or "name resolution" in text or "nodename" in text

    return retry(connect, attempts=attempts, base_s=5, what=f"connect to Lakebase {host}", retry_if=transient)


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)

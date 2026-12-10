"""Runtime settings — every value comes from the environment the bundle injects (``resources/app.yml``).

Nothing workspace-specific is hard-coded: another workspace gets its own catalog, Lakebase project, warehouse, jobs
and admins from its own deployment.

| env                              | meaning                                                                    |
|----------------------------------|----------------------------------------------------------------------------|
| ERPINV_APP_NAME                  | app name (titles, Where-it-runs links)                                     |
| ERPINV_CATALOG                   | Unity Catalog catalog                                                      |
| ERPINV_BRONZE_SCHEMA / _SILVER_  | UC schemas of the landed extracts / conformed positions (links, ER model)  |
| ERPINV_GOLD_SCHEMA               | UC gold schema (fact, dims, reference, DQ) — the warehouse tier            |
| ERPINV_SERVING_SCHEMA            | Lakebase Postgres schema of the synced gold tables (``erp_inv_serving``)   |
| ERPINV_APP_SCHEMA                | Lakebase app-native schema (``erpinv_app``: rules, requests, admins, audit) |
| ERPINV_WAREHOUSE_ID              | SQL warehouse of the warehouse tier                                        |
| ERPINV_LAKEBASE_PROJECT          | Lakebase autoscaling project                                               |
| ERPINV_LAKEBASE_BRANCH           | live branch (default ``production``)                                       |
| ERPINV_LAKEBASE_ENDPOINT         | endpoint on the live branch (default ``primary``)                          |
| ERPINV_LAKEBASE_DATABASE         | Postgres database (default ``databricks_postgres``)                        |
| ERPINV_PLATFORM_ADMINS           | ``<deployer>,<optional extra bootstrap admins>`` — the first is the deployer |
| ERPINV_DAILY_JOB_ID / _SETUP_    | bundle job ids (admin refresh, run list, Where-it-runs links)              |
| ERPINV_ALLOW_MUTATIONS           | ``false`` = read-only kiosk: every write answers 503                       |
| ERPINV_REQUIRE_SECOND_APPROVER   | ``true`` = the requester of a rule change cannot approve it                |
| ERPINV_DEV_USER                  | identity used locally when no ``X-Forwarded-Email`` header is present      |
| ERPINV_PROFILE                   | CLI profile for local runs (ignored on Databricks Apps)                    |
| ERPINV_FORCE_TIER                | ``lakebase`` / ``warehouse`` / ``snapshot`` — pin the read tier (dev)      |
| ERPINV_CACHE_TTL_S               | read cache TTL in seconds (default 60; 0 disables)                         |
| ERPINV_SNAPSHOT_DIR              | snapshot tier directory (default ``app/backend/data/snapshot``)            |
| ERPINV_PORT                      | local port (Databricks Apps injects ``DATABRICKS_APP_PORT``, which wins)   |
| ERPINV_SKIP_STARTUP_CHECK        | ``1`` skips the background app-store check + warm-up (tests)               |
"""
from __future__ import annotations

import functools
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from backend import __version__

if TYPE_CHECKING:  # pragma: no cover
    from databricks.sdk import WorkspaceClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
MODEL_DIR = BACKEND_DIR / "model"
DEFAULT_SNAPSHOT_DIR = BACKEND_DIR / "data" / "snapshot"
TIER_NAMES = ("lakebase", "warehouse", "snapshot")
_PLAIN_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    if value is None:
        return default
    value = value.strip()
    # Databricks Apps rejects empty env values, so a bundle may pass the sentinel "none" for "unset".
    return default if value.lower() in ("", "none", "null") else value


def _flag(name: str, default: bool) -> bool:
    return _env(name, "true" if default else "false").lower() in ("1", "true", "yes", "on")


def _float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def parse_emails(raw: str) -> tuple[str, ...]:
    """``"a@x.com, B@y.com,"`` → ``("a@x.com", "b@y.com")`` (order kept, duplicates and blanks dropped)."""
    seen: list[str] = []
    for part in (raw or "").replace(";", ",").split(","):
        email = part.strip().strip('"').strip("'").lower()
        if email and "@" in email and email not in seen:
            seen.append(email)
    return tuple(seen)


@dataclass(frozen=True, kw_only=True)
class Settings:
    app_name: str
    catalog: str
    bronze_schema: str
    silver_schema: str
    gold_schema: str
    serving_schema: str
    app_schema: str
    warehouse_id: str
    lakebase_project: str
    lakebase_branch: str
    lakebase_endpoint: str
    lakebase_database: str
    platform_admins: tuple[str, ...]          # deployer first, then optional bootstrap admins
    daily_job_id: str | None
    setup_job_id: str | None
    allow_mutations: bool
    require_second_approver: bool
    dev_user: str | None
    profile: str | None
    force_tier: str | None
    cache_ttl_s: float
    snapshot_dir: Path = field(default=DEFAULT_SNAPSHOT_DIR)
    on_databricks_apps: bool = False
    version: str = __version__

    @property
    def deployer(self) -> str | None:
        return self.platform_admins[0] if self.platform_admins else None

    def uc_table(self, table: str, schema: str | None = None) -> str:
        """Backticked ``catalog.schema.table`` (gold schema by default) for warehouse SQL."""
        return f"`{self.catalog}`.`{schema or self.gold_schema}`.`{table}`"

    @property
    def endpoint_path(self) -> str:
        return f"projects/{self.lakebase_project}/branches/{self.lakebase_branch}/endpoints/{self.lakebase_endpoint}"

    def invalid_identifiers(self) -> list[str]:
        """Schema names used unquoted-safe in SQL must be plain lowercase identifiers."""
        names = {"ERPINV_SERVING_SCHEMA": self.serving_schema, "ERPINV_APP_SCHEMA": self.app_schema,
                 "ERPINV_GOLD_SCHEMA": self.gold_schema}
        return [f"{k}={v!r}" for k, v in names.items() if not _PLAIN_IDENT.match(v)]


def _load() -> Settings:
    app_name = _env("ERPINV_APP_NAME", "erp-inventory-snapshot")
    force = _env("ERPINV_FORCE_TIER").lower() or None
    if force not in TIER_NAMES:
        force = None
    dev_user = _env("ERPINV_DEV_USER").lower() or None
    return Settings(
        app_name=app_name,
        catalog=_env("ERPINV_CATALOG"),
        bronze_schema=_env("ERPINV_BRONZE_SCHEMA", "erp_inv_bronze"),
        silver_schema=_env("ERPINV_SILVER_SCHEMA", "erp_inv_silver"),
        gold_schema=_env("ERPINV_GOLD_SCHEMA", "erp_inv_gold"),
        serving_schema=_env("ERPINV_SERVING_SCHEMA", "erp_inv_serving"),
        app_schema=_env("ERPINV_APP_SCHEMA", "erpinv_app"),
        warehouse_id=_env("ERPINV_WAREHOUSE_ID") or _env("DATABRICKS_WAREHOUSE_ID"),
        lakebase_project=_env("ERPINV_LAKEBASE_PROJECT", app_name),
        lakebase_branch=_env("ERPINV_LAKEBASE_BRANCH", "production"),
        lakebase_endpoint=_env("ERPINV_LAKEBASE_ENDPOINT", "primary"),
        lakebase_database=_env("ERPINV_LAKEBASE_DATABASE") or _env("PGDATABASE", "databricks_postgres"),
        platform_admins=parse_emails(_env("ERPINV_PLATFORM_ADMINS")),
        daily_job_id=_env("ERPINV_DAILY_JOB_ID") or None,
        setup_job_id=_env("ERPINV_SETUP_JOB_ID") or None,
        allow_mutations=_flag("ERPINV_ALLOW_MUTATIONS", True),
        require_second_approver=_flag("ERPINV_REQUIRE_SECOND_APPROVER", False),
        dev_user=dev_user,
        profile=_env("ERPINV_PROFILE") or None,
        force_tier=force,
        cache_ttl_s=max(0.0, _float("ERPINV_CACHE_TTL_S", 60.0)),
        snapshot_dir=Path(_env("ERPINV_SNAPSHOT_DIR", str(DEFAULT_SNAPSHOT_DIR))),
        on_databricks_apps=bool(os.environ.get("DATABRICKS_APP_NAME") or os.environ.get("DATABRICKS_APP_PORT")),
    )


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    return _load()


_client: "WorkspaceClient | None" = None
_client_lock = threading.Lock()


def reset_settings() -> None:
    """Re-read the environment (tests, local env changes). Also drops the cached workspace client."""
    global _client
    get_settings.cache_clear()
    with _client_lock:
        _client = None


def workspace_client() -> "WorkspaceClient":
    """One WorkspaceClient per process.

    On Databricks Apps the runtime injects the app service principal (``DATABRICKS_CLIENT_ID`` /
    ``DATABRICKS_CLIENT_SECRET``) and the SDK default chain picks it up — never a profile there. Locally
    ``ERPINV_PROFILE`` selects the CLI profile.
    """
    global _client
    with _client_lock:
        if _client is None:
            from databricks.sdk import WorkspaceClient

            profile = get_settings().profile
            if profile and not os.environ.get("DATABRICKS_CLIENT_ID"):
                _client = WorkspaceClient(profile=profile)
            else:
                _client = WorkspaceClient()
        return _client


def workspace_host() -> str:
    """``https://<workspace>`` without a trailing slash, or "" when it cannot be resolved. Never raises."""
    host = os.environ.get("DATABRICKS_HOST", "")
    if not host:
        try:
            host = workspace_client().config.host or ""
        except Exception:  # noqa: BLE001 — link builders must never fail
            host = ""
    host = host.rstrip("/")
    if host and not host.startswith("http"):
        host = f"https://{host}"
    return host

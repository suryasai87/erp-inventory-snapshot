"""Where it runs — deep links to every resource of this deployment, built at request time from the injected
settings and the ids the setup job recorded in UC ``app_settings``. Nothing is hard-coded, so another workspace gets
its own links. A link is only listed when its URL can be built. Never fails.
"""
from __future__ import annotations

from typing import Any, Callable

from backend.core import app_settings
from backend.core.config import get_settings, workspace_host
from backend.governance.jobs import job_url

NOTE = "Opening a link uses your own permissions."


def _link(label: str, url: str | None, kind: str, detail: str | None = None) -> dict[str, Any] | None:
    if not url:
        return None
    return {"label": label, "url": url, "kind": kind, "detail": detail}


def groups() -> dict[str, Any]:
    s = get_settings()
    host = workspace_host()
    at: Callable[[str], str | None] = (lambda p: f"{host}{p}") if host else (lambda p: None)
    kv = app_settings.get_all(wait_s=3.0)
    project = kv.get("lakebase_project") or s.lakebase_project
    daily = s.daily_job_id or kv.get("daily_job_id")
    setup = s.setup_job_id or kv.get("setup_job_id")
    cat = s.catalog
    metric_view = kv.get("metric_view") or (f"{cat}.{s.gold_schema}.mv_inventory_snapshot" if cat else None)
    out: list[dict[str, Any]] = []

    def group(title: str, *links: dict | None) -> None:
        kept = [x for x in links if x]
        if kept:
            out.append({"title": title, "links": kept})

    def uc(path: str) -> str | None:
        return at("/explore/data/" + path.replace(".", "/")) if cat else None

    group("Lakebase — serving and governed rules",
          _link("Project", at(f"/lakebase/projects/{project}") if project else None, "lakebase_project", project),
          _link(f"Branch {s.lakebase_branch}", at(f"/lakebase/projects/{project}/branches/{s.lakebase_branch}")
                if project else None, "lakebase_branch",
                f"endpoint {s.lakebase_endpoint}" + (f" · {kv['lakebase_endpoint_host']}" if kv.get("lakebase_endpoint_host") else "")),
          _link(f"Serving schema {s.serving_schema} (synced gold, read-only)", uc(f"{cat}.{s.serving_schema}"),
                "uc_schema", f"{cat}.{s.serving_schema}"),
          _link(f"App schema {s.app_schema} (rules, requests, admins, audit)",
                at(f"/lakebase/projects/{project}/branches/{s.lakebase_branch}") if project else None,
                "lakebase_schema", f"{s.lakebase_database}.{s.app_schema}"))
    group("Unity Catalog — medallion",
          _link(f"Catalog {cat}", uc(cat), "uc_catalog", cat),
          _link(f"Bronze {s.bronze_schema} (landed ERP extracts)", uc(f"{cat}.{s.bronze_schema}"), "uc_schema",
                f"{cat}.{s.bronze_schema}"),
          _link(f"Silver {s.silver_schema} (conformed positions)", uc(f"{cat}.{s.silver_schema}"), "uc_schema",
                f"{cat}.{s.silver_schema}"),
          _link(f"Gold {s.gold_schema} (fact, dimensions, DQ, reference)", uc(f"{cat}.{s.gold_schema}"), "uc_schema",
                f"{cat}.{s.gold_schema}"),
          _link("Fact fact_inventory_snapshot_daily", uc(f"{cat}.{s.gold_schema}.fact_inventory_snapshot_daily"),
                "uc_table", f"{cat}.{s.gold_schema}.fact_inventory_snapshot_daily"),
          _link("Metric view", uc(metric_view) if metric_view else None, "metric_view", metric_view))
    history = (f"history {kv['history_start']} … {kv['history_end']}"
               if kv.get("history_start") and kv.get("history_end") else None)
    group("Jobs",
          _link(f"{s.app_name}-daily (land → rules sync → conform → snapshot → DQ → serve)", job_url(daily), "job",
                f"job {daily}" if daily else None),
          _link(f"{s.app_name}-setup (history install + Lakebase)", job_url(setup), "job",
                f"job {setup}" + (f" · {history}" if history else "") if setup else None))
    group("Compute",
          _link(f"Databricks App {s.app_name}", at(f"/apps/{s.app_name}"), "app", s.app_name),
          _link("SQL warehouse", at(f"/sql/warehouses/{s.warehouse_id}") if s.warehouse_id else None, "sql_warehouse",
                s.warehouse_id or None))
    return {"groups": out, "workspace_host": host or None, "note": NOTE}

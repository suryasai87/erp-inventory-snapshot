"""Shipped-code hygiene: no hard-coded emails, no TODO / FIXME / mock in backend code, model copies in sync, pinned
requirements, the bundle app resource wires every setting the backend reads."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
BACKEND_CODE = [APP / "app.py", APP / "requirements.txt", *sorted((APP / "backend").rglob("*.py"))]


def _text_files(base: Path):
    for p in base.rglob("*"):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".gz", ".png", ".jpg", ".woff", ".woff2", ".ico"):
            yield p


def test_no_hard_coded_emails_anywhere_in_app():
    hits = []
    for p in _text_files(APP):
        text = p.read_text(encoding="utf-8", errors="ignore").lower()
        for needle in ("you@example.com", "@databricks.com"):
            if needle in text:
                hits.append(f"{p.relative_to(ROOT)}: {needle}")
    assert not hits, hits


def test_no_todo_fixme_or_mock_in_backend_code():
    pat = re.compile(r"\b(TODO|FIXME|XXX)\b|mock", re.IGNORECASE)
    hits = [f"{p.relative_to(ROOT)}:{i}" for p in BACKEND_CODE
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if pat.search(line)]
    assert not hits, hits


def test_shipped_model_copies_equal_the_contracts():
    for name in ("sources.yml", "warehouse.yml", "lakebase_app.sql"):
        assert (APP / "backend" / "model" / name).read_bytes() == (ROOT / "model" / name).read_bytes(), \
            f"app/backend/model/{name} drifted — run python3 scripts/sync_model.py"


def test_requirements_are_pinned_and_complete():
    reqs = [line.strip() for line in (APP / "requirements.txt").read_text().splitlines()
            if line.strip() and not line.startswith("#")]
    assert all("==" in r for r in reqs), reqs
    names = {re.split(r"[\[=]", r)[0].lower() for r in reqs}
    assert {"fastapi", "uvicorn", "databricks-sdk", "psycopg", "psycopg-pool", "pyyaml"} <= names
    assert any(r.startswith("psycopg[binary]") for r in reqs)


def test_no_package_marker_at_app_root():
    assert not (APP / "__init__.py").exists()


def test_bundle_app_resource_wires_every_setting():
    doc = yaml.safe_load((ROOT / "resources" / "app.yml").read_text())
    app = doc["resources"]["apps"]["erpinv_app"]
    assert app["source_code_path"] == "../app" and app["config"]["command"] == ["python", "app.py"]
    assert app.get("compute_size") == "MEDIUM"
    assert "user_api_scopes" not in app
    env = {e["name"]: e for e in app["config"]["env"]}
    used = set(re.findall(r'"(ERPINV_[A-Z_]+)"', (APP / "backend" / "core" / "config.py").read_text()))
    local_only = {"ERPINV_DEV_USER", "ERPINV_PROFILE", "ERPINV_FORCE_TIER", "ERPINV_CACHE_TTL_S", "ERPINV_SNAPSHOT_DIR",
                  "ERPINV_PORT", "ERPINV_SKIP_STARTUP_CHECK"}
    assert used - local_only <= set(env), sorted(used - local_only - set(env))
    assert "${workspace.current_user.userName}" in env["ERPINV_PLATFORM_ADMINS"]["value"]
    assert env["ERPINV_WAREHOUSE_ID"]["value_from"] == "sql-warehouse"
    assert env["ERPINV_DAILY_JOB_ID"]["value"] == "${resources.jobs.erpinv_daily.id}"
    assert env["ERPINV_SETUP_JOB_ID"]["value"] == "${resources.jobs.erpinv_setup.id}"
    assert env["ERPINV_REQUIRE_SECOND_APPROVER"]["value"] == "${var.require_second_approver}"
    res = {r["name"]: r for r in app["resources"]}
    assert res["sql-warehouse"]["sql_warehouse"]["permission"] == "CAN_USE"
    assert res["postgres"]["postgres"]["permission"] == "CAN_CONNECT_AND_CREATE"
    assert res["postgres"]["postgres"]["branch"].endswith("/branches/production")
    assert res["postgres"]["postgres"]["database"].endswith("/databases/databricks-postgres")
    assert res["daily-job"]["job"] == {"id": "${resources.jobs.erpinv_daily.id}", "permission": "CAN_MANAGE_RUN"}
    assert res["setup-job"]["job"] == {"id": "${resources.jobs.erpinv_setup.id}", "permission": "CAN_MANAGE_RUN"}
    for e in env.values():
        assert "@" not in str(e.get("value", "")), e

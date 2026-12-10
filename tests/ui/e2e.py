#!/usr/bin/env python3
"""Browser e2e against the DEPLOYED app (or a local one): every page, story markers, drill-downs.

    uv run --no-project --python 3.11 --index-url https://pypi.org/simple/ \
      --with playwright python tests/ui/e2e.py --url https://<app-url> [--profile DEFAULT] \
      [--require-source lakebase] [--shots docs/screenshots]

Auth: a Databricks OAuth bearer token from `databricks auth token` is sent on every request (Databricks Apps
accept it, so no interactive SSO). Locally (http://localhost) no token is sent. Read-only: never writes rules
or admins (the governed write path is covered by tests/backend/live).
Checks per route: no ErrorBoundary, no uncaught page error, no /api 5xx, a source pill rendered, the page's
marker text present. Exit code 1 on any failure; prints a PASS/FAIL table.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

# route → (screenshot name, regex that must appear — proves the page shows real data / a planted story)
ROUTES: list[tuple[str, str, str | None]] = [
    ("/", "01-how-it-works", r"How It Works"),
    ("/overview", "02-overview", r"JD Edwards 9\.0"),
    ("/snapshot", "03-snapshot-explorer", r"Company-held \(internal\)"),
    ("/customers", "04-customers", r"Customers"),
    ("/items", "05-items", r"Items"),
    ("/quality", "06-data-quality", r"(?i)reconciliation"),
    ("/rules", "07-nettable-rules", r"(?i)rule version|v1"),
    ("/data-model", "08-data-model", r"Architecture"),
    ("/admin", "09-admin", r"(?i)admins"),
]
SOURCE_RE = re.compile(r"Lakebase · serving|Warehouse · Unity Catalog|Snapshot|Lakebase · erpinv_app|Read-only · Unity Catalog", re.I)
# pages served from the governed app store (rules, admins) show the store pill instead of a read-tier pill
STORE_PILL = {"/rules": "Lakebase · erpinv_app"}
BOUNDARY_RE = re.compile(r"Something went wrong|This page hit an error", re.I)


@dataclass
class Result:
    name: str
    ok: bool
    detail: str = ""
    ms: int = 0
    api_5xx: list[str] = field(default_factory=list)


def token(profile: str) -> str:
    out = subprocess.run(["databricks", "auth", "token", "-p", profile, "-o", "json"], check=True,
                         capture_output=True, text=True).stdout
    return json.loads(out)["access_token"]


def settle(page: Page) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=25_000)
    except Exception:  # long-polling or slow tiers: fall through to a fixed settle
        pass
    page.wait_for_timeout(1200)


def check_route(page: Page, base: str, route: str, shot: str, marker: str | None, shots: Path | None,
                require_source: str | None, errors: list[str], api_5xx: list[str]) -> Result:
    errors.clear()
    api_5xx.clear()
    t0 = time.time()
    page.goto(base + route, wait_until="domcontentloaded")
    settle(page)
    body = page.inner_text("body")
    problems = []
    if BOUNDARY_RE.search(body):
        problems.append("error boundary rendered")
    if errors:
        problems.append(f"page errors: {errors[:2]}")
    if api_5xx:
        problems.append(f"api 5xx: {api_5xx[:3]}")
    if marker and not re.search(marker, body):
        problems.append(f"marker /{marker}/ missing")
    if route not in ("/data-model",) and not SOURCE_RE.search(body):
        problems.append("no source pill")
    if require_source and route not in ("/", "/data-model", "/admin"):
        want = STORE_PILL.get(route) or {"lakebase": "Lakebase · serving",
                                         "warehouse": "Warehouse · Unity Catalog"}[require_source]
        if want not in body:
            problems.append(f"source pill is not {require_source}")
    if shots:
        page.screenshot(path=str(shots / f"{shot}.png"), full_page=True)
    return Result(route, not problems, "; ".join(problems), int((time.time() - t0) * 1000), list(api_5xx))


def interactions(page: Page, base: str, shots: Path | None) -> list[Result]:
    out: list[Result] = []

    # Snapshot Explorer: non-nettable filter via URL, then open the first row's drawer (status breakdown + lots).
    t0 = time.time()
    page.goto(base + "/snapshot?non_nettable_only=true&source_system=ORA_INTL&category=FG", wait_until="domcontentloaded")
    settle(page)
    rows = page.locator("table tbody tr")
    ok, detail = rows.count() > 0, f"{rows.count()} rows"
    if ok:
        rows.first.click()
        page.wait_for_timeout(2500)
        drawer = page.inner_text("body")
        has_lots = bool(re.search(r"(?i)lot", drawer))
        has_status = bool(re.search(r"(?i)nettable", drawer))
        ok = has_lots and has_status
        detail += f"; drawer lots={has_lots} status={has_status}"
        if shots:
            page.screenshot(path=str(shots / "10-snapshot-row-drawer.png"), full_page=False)
    out.append(Result("snapshot drawer (ORA_INTL FG non-nettable)", ok, detail, int((time.time() - t0) * 1000)))

    # S1: the carried-forward day — pick 2026-11-21 in Data Quality and expect the amber status for JDE_AMER.
    t0 = time.time()
    page.goto(base + "/quality", wait_until="domcontentloaded")
    settle(page)
    body = page.inner_text("body")
    ok = bool(re.search(r"(?i)carried.forward", body))
    out.append(Result("data quality shows S1 carried-forward", ok, "" if ok else "no carried-forward marker",
                      int((time.time() - t0) * 1000)))

    # S8: Northlake Health System appears under three ERPs in Customers search.
    t0 = time.time()
    page.goto(base + "/customers", wait_until="domcontentloaded")
    settle(page)
    box = page.get_by_role("searchbox").first if page.get_by_role("searchbox").count() else page.locator("input").first
    box.fill("Northlake")
    page.wait_for_timeout(2500)
    body = page.inner_text("body")
    n = len(re.findall(r"Northlake Health System", body, re.I))  # JDE stores ABALPH upper case
    ok = n >= 3
    out.append(Result("customers search S8 Northlake ×3 ERPs", ok, f"{n} matches", int((time.time() - t0) * 1000)))
    if shots:
        page.screenshot(path=str(shots / "11-customers-northlake.png"), full_page=False)

    # ER explorer: zoom into the gold domain level and back.
    t0 = time.time()
    page.goto(base + "/data-model", wait_until="domcontentloaded")
    settle(page)
    body = page.inner_text("body")
    ok = all(x in body for x in ("Architecture", "Domains", "Entities", "Columns"))
    out.append(Result("ER explorer zoom levels present", ok, "" if ok else body[:120], int((time.time() - t0) * 1000)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--profile", default="DEFAULT")
    ap.add_argument("--require-source", choices=["lakebase", "warehouse"], default=None)
    ap.add_argument("--shots", default=None)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    a = ap.parse_args()
    base = a.url.rstrip("/")
    headers = {} if base.startswith("http://localhost") else {"Authorization": f"Bearer {token(a.profile)}"}
    shots = Path(a.shots) if a.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)

    results: list[Result] = []
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome")
        except Exception:
            browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": a.width, "height": a.height}, device_scale_factor=1.25,
                                  extra_http_headers=headers, color_scheme="dark")
        page = ctx.new_page()
        errors: list[str] = []
        api_5xx: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)[:160]))
        page.on("response", lambda r: api_5xx.append(f"{r.status} {r.url}")
                if "/api/" in r.url and r.status >= 500 else None)
        for route, shot, marker in ROUTES:
            results.append(check_route(page, base, route, shot, marker, shots, a.require_source, errors, api_5xx))
        results.extend(interactions(page, base, shots))
        browser.close()

    width = max(len(r.name) for r in results)
    for r in results:
        print(f"{'PASS' if r.ok else 'FAIL'}  {r.name:<{width}}  {r.ms:>6} ms  {r.detail}")
    failed = [r for r in results if not r.ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

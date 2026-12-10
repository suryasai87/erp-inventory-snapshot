# Multi-ERP Inventory Snapshot — project memory

Daily periodic-snapshot fact of **Inventory on Hand and Nettable Inventory** (FG / RM / WIP) at
**Customer × Item** across six ERPs (JDE APAC, Oracle INTL, SAP S4, JD Edwards Americas 9.0, JD Edwards EMEA 9.1,
Oracle Americas), served from Lakebase to a Databricks App. Customer-neutral synthetic enterprise
"Orthova Medical (synthetic)".

## Contracts (single source of truth — read these first)
- `contracts/SNAPSHOT_FACT_DESIGN.md` — grain, measures, stock statuses, nettable definition, per-ERP conformance, load, DQ.
- `model/sources.yml` — bronze: every landed ERP table and column (stored the way the ERP stores it).
- `model/warehouse.yml` — reference / silver / gold tables, primary keys, `serve: true` ⇒ Lakebase synced table,
  Lakebase app tables (`erpinv_app`).
- `contracts/synthetic_spec.md` — generator volumes, encoding traps T1–T10, planted stories S1–S12 that verify asserts.
- `contracts/api.md` — every API endpoint and response shape.
Change a contract only in its file. The app ships copies of `model/*.yml` under `app/backend/model/`
(Apps deploy only `source_code_path`) — `scripts/sync_model.py` copies them and a drift test keeps them equal.

## Layout and ownership (parallel build — stay inside your area)
| Path | Owner track |
|---|---|
| `databricks.yml`, `CLAUDE.md`, `contracts/`, `model/`, `docs/`, `README.md`, `scripts/deploy.sh` | lead |
| `src/synth/`, `src/pipeline/`, `src/setup/`, `resources/jobs.yml`, `tests/data/`, `tests/pipeline/`, `tests/setup/`, `scripts/export_snapshot.py` (writes `app/backend/data/snapshot/`) | data |
| `app/app.py`, `app/requirements.txt`, `app/backend/**` (except `data/snapshot/*.json.gz`), `resources/app.yml`, `tests/backend/`, `scripts/sync_model.py` | backend |
| `frontend/**` (builds into `app/static/`) | frontend |
If you need something in another track's area, write it in your final report instead of editing it.

## House rules (global standards)
- Modern stack: React 19 + Vite + TS + Tailwind v4 HSL tokens + framer-motion + recharts + lucide; FastAPI monolith serves the built UI.
- How It Works first in the sidebar (animated dots flow + architecture + Where it runs). ER data-model explorer
  (Architecture → Domains → Entities → Columns, Export SVG / PNG) on the Data Model page.
- Never crash: reads Lakebase serving → warehouse gold → shipped snapshot through ONE choke point, reads never 5xx,
  a source pill on every page (amber "Snapshot" when degraded); writes fail loudly (400 → 503 → 403 → 409).
- Governed-but-editable: nettable rules are business-authored in Lakebase; propose → exact impact preview → admin
  approve/reject; every change versioned + audited; past snapshots never re-stated.
- Deployer is admin automatically (`ERPINV_PLATFORM_ADMINS` includes `${workspace.current_user.userName}`); admins grant/revoke
  admin to any email in-app with a reason; never hard-code an email (a test greps shipped code for hard-coded emails).
- npm via `https://registry.npmjs.org/`, pip via `https://pypi.org/simple/`.
- App entry `python app.py`, bind `$DATABRICKS_APP_PORT`; stage the built UI into `app/static` (sync honours .gitignore,
  so `app/static` must NOT be gitignored). Never put `__init__.py` at `app/` root.

## Traps (inherited from earlier builds — do not rediscover)
- Lakebase synced tables are read-only in Postgres; need a primary key; app-native tables live in `erpinv_app`.
- SNAPSHOT synced tables do not re-sync on re-create: trigger the table's pipeline. TRIGGERED mode needs Change Data Feed on the
  source Delta table, and `last_sync` does NOT advance on a no-op update (auto-OPTIMIZE commits are never synced): fresh =
  synced Delta version ≥ the source's latest data-changing commit AND the started update COMPLETED (`src/setup/lakebase_setup.py`).
- A daily-job task excluded by a condition excludes its dependants: `rules_sync` joins both branches with `run_if: AT_LEAST_ONE_SUCCESS`.
- App SP connects to Lakebase only as a LAKEBASE_OAUTH_V1 identity role (the app `postgres` resource creates
  `dbrx-apps-<client id>` on bind; register it via `w.postgres.create_role` if missing). Role ids match
  `^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$`. Grants: USAGE + SELECT on `erp_inv_serving`, USAGE + DML on `erpinv_app`,
  plus `ALTER DEFAULT PRIVILEGES` (re-created tables otherwise lose grants).
- Serverless job tasks report `sys.exit(0)` as FAILED — exit only on error. Environment 5 = Python 3.12, numpy 2.1.3,
  pandas 2.2.3 (pins of core packages are silently ignored). databricks-sdk ≥ 0.81 / protobuf must stay out of Spark tasks
  (separate `rest` environment).
- Spark Connect has no `errorifexists` save mode; use `"error"`. `spark.catalog.tableExists()` is unreliable in SDP (no SDP here).
- psycopg: `%` in identifiers must be doubled; pool `check=ConnectionPool.check_connection` (scale-to-zero drops connections).
- Laptop → Lakebase can time out (IP ACL / VPN egress flaps) — retry; the deployed app is unaffected.
- `WorkspaceClient()` with an unreachable host hangs — offline tests leave `DATABRICKS_HOST` unset and patch config.
- Never pipe a test run into `tail` before a commit (`tests | tail && commit` hides failures).
- Databricks Apps `user_api_scopes`: don't list any (the app acts as its SP).


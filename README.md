# Multi-ERP Inventory Snapshot

A daily **periodic-snapshot fact of Inventory on Hand and Nettable Inventory** for Finished Goods, Raw Material and
Work in Process, at **Customer × Item**, conformed from six ERP instances, plus the app inventory users work in.

| ERP | Platform | Adapter |
|---|---|---|
| JDE APAC, JD Edwards Americas 9.0, JD Edwards EMEA 9.1 | JD Edwards EnterpriseOne 9.2 / 9.0 / 9.1 | one JDE adapter |
| Oracle INTL, Oracle Americas | Oracle E-Business Suite R12.2 | one Oracle adapter |
| SAP S4 | SAP S/4HANA 2023 | SAP adapter |

All data is synthetic ("Orthova Medical (synthetic)"). The bronze extracts are stored the way each ERP stores them.

- **Design (start here):** [contracts/SNAPSHOT_FACT_DESIGN.md](contracts/SNAPSHOT_FACT_DESIGN.md)
- **Full documentation:** [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md), 

## The fact

`main.erp_inv_gold.fact_inventory_snapshot_daily`

**Grain:** `snapshot_date × source_system × customer_key × item_key × inventory_category`.

**Measures:**
- on-hand, nettable and non-nettable quantity, plus one quantity column per conformed stock status (10 of them);
- on-hand, nettable and non-nettable value in USD;
- nettable quantity expiring within 30 days;
- lot and position counts;
- `rule_version`, `is_carried_forward`.

**Behaviour:**
- **Semi-additive over time:** always filter one snapshot date.
- **Nettable** comes from a governed rule (ERP × holding type × stock status). It is authored in Lakebase and changed in the app through propose → exact impact preview → admin approval. Past snapshots are never restated.
- **Idempotent daily load:** `INSERT … REPLACE WHERE snapshot_date`. A missing extract is carried forward for up to 3 days and flagged.

## What's in the box

| Feature | Where |
|---|---|
| Bronze landing of 36 ERP tables (JDE F41021/F4108/F4101/F4105/F0006/F4801…, Oracle MOQD/MSI/subinventories/lots/WIP…, SAP MARD/MCHB/MSKU/MCH1/MBEW/AFPO…) | `erp_inv_bronze`, `src/synth/` |
| Per-ERP conformance to one atomic position table (decodes Julian dates, implied decimals, MCU padding, SAP batch double count, leading zeros, price unit, lot-over-subinventory status, vendor-owned exclusion) | `src/pipeline/sql/silver_position_*.sql` → `erp_inv_silver.inv_position_daily` |
| Gold fact, daily aggregate, latest positions, dims, load audit, 9 DQ checks | `src/pipeline/sql/2*–4*.sql` → `erp_inv_gold` |
| Metric view with semi-additive (`last`) measures | `erp_inv_gold.mv_inventory_snapshot` |
| Lakebase serving (13 synced tables) + governed app store (`erpinv_app`) | project `erp-inventory-snapshot` |
| Jobs: `erp-inventory-snapshot-setup` (history install + verify) and `erp-inventory-snapshot-daily` (06:00 UTC) | `resources/jobs.yml` |
| App pages: How It Works, Inventory Overview, Snapshot Explorer, Customers, Items, Data Quality, Nettable Rules, Data Model (ER explorer), Admin | `app/`, `frontend/` |

## Quick start

```bash
scripts/deploy.sh -p DEFAULT                 # bundle → setup job (90-day history, verify) → app → 200 check
scripts/deploy.sh --code-only -p DEFAULT     # UI + app code only
```

## Tests

| Suite | Command | Result (2026-12-09) |
|---|---|---|
| Data (generator, traps, oracle, SQL static, jobs) | `.venv/bin/pytest tests/data tests/pipeline tests/setup` | 86 passed |
| Backend (API contract, tier degradation, write order, rules, admins) | `scripts/test_backend.sh` | 162 passed (+13 live passed) |
| Frontend | `cd frontend && npx vitest run` | 99 passed |
| Live acceptance (oracle = live fact on all 90 days, stories S1–S12, DQ) | `src/setup/verify.py` (setup job task) | 26/26 |
| Browser e2e on the deployed app | `tests/ui/e2e.py --url <app> --require-source lakebase` | 13/13 |

## Layout

```
contracts/   design, synthetic spec, API contract        model/   bronze + gold contracts, Lakebase app DDL
src/synth/   deterministic generator + oracle            src/pipeline/   conformance + snapshot SQL, runner
src/setup/   job entrypoints (land, build, verify, rules_sync, lakebase_setup, metric_view)
app/         FastAPI monolith (app.py, backend/, static/) frontend/   React 19 + Vite + Tailwind v4
resources/   app + jobs bundle resources                 scripts/   deploy, export_snapshot, sync_model, tests
tests/       data, pipeline, setup, backend, ui
```

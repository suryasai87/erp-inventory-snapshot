# Multi-ERP Inventory Snapshot: project documentation

> Figures in §3–§5 are from the reference run of the original build. This copy's generator uses different
> ERP codes, so a fresh install produces slightly different numbers; `src/setup/verify.py` is the source of
> truth for your install.

**User story.** As an Inventory User, I want Inventory on Hand and Nettable Inventory of FG, RM and WIP for six ERPs
(JDE APAC, Oracle INTL, SAP S4, JD Edwards Americas 9.0, JD Edwards EMEA 9.1, Oracle Americas) as a daily snapshot fact
at Customer × Item.

The contract is [contracts/SNAPSHOT_FACT_DESIGN.md](../contracts/SNAPSHOT_FACT_DESIGN.md). This page covers what
was built, where it runs, how it was proven, and how to operate it.

## 1. Key decisions

| Decision | Why |
|---|---|
| **JD Edwards Americas 9.0 / JD Edwards EMEA 9.1 are JD Edwards E1 releases** (assumption) | Three instances share the JDE adapter. Per-instance differences (e.g. JDE EMEA stores quantities with 2 implied decimals) live in `ref_source_system`, not in code. |
| **Grain** `snapshot_date × source_system × customer_key × item_key × inventory_category` | Item and customer numbers are only unique within one ERP. Category is part of the key because an FG item can also have a WIP row, for its quantity still on open work orders. |
| **Customer** = who holds the stock | Consigned field inventory resolves to the hospital, ASC or distributor. Company-held stock is `<SRC>\|INTERNAL`; an unresolvable consignment location is `<SRC>\|UNRESOLVED` with a DQ warning. |
| **Cross-ERP rollups** use `global_customer_id` / `global_item_id` (governed cross-references) | Rollups across ERPs never rely on merging keys. |
| **10 conformed stock statuses with precedence** (EXPIRED > BLOCKED > HOLD > QI > RESTRICTED > RETURNS > IN_TRANSIT > NON_NETTABLE_LOCATION > AVAILABLE; WIP_IN_PROCESS) | Each quantity slice gets exactly one status, so the status columns always sum to on-hand. |
| **Nettable = governed rule** (source × holding type × status), default "AVAILABLE only" | What counts as supply is a business policy (e.g. is QI stock nettable in SAP?). It is versioned, approved in the app, and each fact row records `rule_version`; history is never restated. |
| **Periodic snapshot with `REPLACE WHERE snapshot_date`** | Reruns and backfills are idempotent. A missing extract is carried forward for up to 3 days and flagged, then becomes MISSING. |
| **Reporting currency USD** at the snapshot-date FX rate; standard cost | One comparable value across 9 functional currencies. |

## 2. Architecture and lineage

```
6 ERP instances ──daily extract──► erp_inv_bronze (36 tables, stored as the ERP stores them, + extract_manifest)
                                          │  src/pipeline/sql/silver_position_{jde,oracle,sap}.sql
                                          ▼
                                   erp_inv_silver.inv_position_daily  (atomic: org × location × item × lot × status × customer)
                                          │  30_gold_fact_inventory_snapshot_daily.sql (+ rule version in force)
                                          ▼
         erp_inv_gold: fact_inventory_snapshot_daily · agg_inventory_daily · inv_position_latest · dim_* · ref_*
                       snapshot_load_audit · dq_check_result · mv_inventory_snapshot (metric view)
                                          │  Lakebase synced tables (TRIGGERED + CDF for history tables, SNAPSHOT for rewrites)
                                          ▼
         Lakebase erp-inventory-snapshot / production: erp_inv_serving (13 synced tables) + erpinv_app (governed rules)
                                          │                                          ▲
                                          ▼                                          │ rules_sync (daily step 2)
                         Databricks App erp-inventory-snapshot ── propose → preview → approve ──┘
```

**App read path.** One choke point: Lakebase `erp_inv_serving` → warehouse (UC gold) → a shipped snapshot
(`app/backend/data/snapshot/`, latest date + 90-day aggregates). Reads never return 5xx, and every page shows which tier
answered. Writes go only to Lakebase `erpinv_app` and fail loudly, in the order 400 → 503 → 403 → 409.

## 3. Where it runs (<your-workspace>, profile DEFAULT)

| Resource | Id / name |
|---|---|
| App | `erp-inventory-snapshot`: <your-app-url>, SP client id `<app-sp-client-id>` |
| UC schemas | `main.erp_inv_bronze`, `erp_inv_silver`, `erp_inv_gold`, `erp_inv_serving` |
| Metric view | `main.erp_inv_gold.mv_inventory_snapshot` |
| Lakebase | project `erp-inventory-snapshot`, branch `production`, endpoint `primary`, database `databricks_postgres`, schemas `erp_inv_serving` + `erpinv_app` |
| Setup job | `erp-inventory-snapshot-setup` (<setup-job-id>): init_reference → land (history) → build_snapshot → verify → metric_view ∥ lakebase_setup |
| Daily job | `erp-inventory-snapshot-daily` (<daily-job-id>), 06:00 UTC: check_landing → land → rules_sync → build_snapshot → lakebase_setup (refresh). Params `snapshot_date`, `skip_landing`. |
| Warehouse | Serverless Starter Warehouse `<warehouse-id>` |
| Bundle | `databricks.yml` + `resources/*.yml`, target `dev`; keys `erpinv_app`, `erpinv_setup`, `erpinv_daily`, `erpinv_lakebase` |

## 4. Data volumes (history 2026-09-11 → 2026-12-09, 90 days)

| Table | Rows |
|---|---|
| bronze (36 tables) | 5.81 M |
| silver `inv_position_daily` | 2.31 M (≈ 25.6–27.6 k / day) |
| gold `fact_inventory_snapshot_daily` | 956,270 (10,628 on 2026-12-09) |
| `agg_inventory_daily` / `snapshot_load_audit` / `dq_check_result` | 2,160 / 540 / 4,860 |
| `dim_item` / `dim_customer` | 1,500 / 382 |

KPIs on 2026-12-09: on hand **$207.2M**, nettable **$186.7M (90.1 %)**, non-nettable $20.6M; FG ≈ 74.5 % of value;
consignment ≈ 40.9 % of FG value; 371 customers, 1,485 items.

## 5. Proof

| Check | Result |
|---|---|
| `verify.py`: the oracle (computed from the generator's truth, not from bronze or SQL) equals the live fact | 2,160 date × source × category × holding groups over 90 days, 0 mismatches. Exact row match on 2026-11-21, 2026-11-30 and 2026-12-09, 0 differences. |
| DQ gates on every source-day | reconciliation, WIP reconciliation, duplicate grain, status sum and unmapped category all 0 |
| Planted stories S1–S12 | all PASS (see below) |
| Metric view = fact (2026-12-09) | all 8 measures equal |
| Lakebase parity | 13 synced tables, Postgres count = UC count |
| Idempotent rerun (daily job, same date, `skip_landing=true`) | rows and totals unchanged, 0 duplicate keys |
| Offline tests | data 86, backend 162, frontend 99: all pass |
| Live backend tests (real Lakebase + warehouse) | 13 passed, including the full rule-request round trip (the impact preview equals Σ `quality_inspection_qty` in the warehouse) |
| Browser e2e on the deployed app | 13/13, every page served by Lakebase |

**Stories made visible in the app**

| ID | What you see |
|---|---|
| S1 | JD Edwards Americas 9.0 extract missing on 2026-11-21: Data Quality shows CARRIED_FORWARD from 11-20 and the trend marks the day. |
| S2 | Oracle INTL hip-stem lots quarantined 11-25 → 12-04: FG blocked quantity jumps from 237 to ~2,400, then returns to 182. |
| S3 | Oracle Americas consigned sterile lots expire 11-30: expiring ≤ 30 d in November, expired at customers until they are replaced on 12-07. |
| S4 | SAP batch-managed stock appears in MARD and MCHB; the naive sum would be 1.44× the fact. |
| S5 | JD Edwards EMEA 9.1 implied decimals; the naive sum would be 100× the fact. |
| S6 | JD Edwards Americas 9.0 negative on-hand (backflush), 6–10 positions a day; DQ warning. |
| S7 | Two Oracle Americas consignment subinventories without a customer → `ORA_AMER\|UNRESOLVED`; DQ warning. |
| S8 | Northlake Health System (GC-00001) in Oracle Americas, SAP S4 and JD Edwards Americas 9.0; Customers shows them as siblings. |
| S9 | SAP custom material type ZIMP is mapped to FG; 0 unmapped. |
| S10 | SAP storage location RT01 is excluded from MRP (DISKZ 2) → non-nettable location. |
| S11 | Oracle Americas vendor-owned consigned RM is excluded from on-hand (DQ INFO). |
| S12 | JDE APAC raw-material receipts sit in quality inspection (lot status Q) for 2–6 days. |

## 6. Runbook

- **Full install / other workspace:** `scripts/deploy.sh -t <target> -p <profile>`. Add a target in `databricks.yml` with `catalog` and `warehouse_id`.
- **Code-only app update:** `scripts/deploy.sh --code-only -p DEFAULT`.
- **Re-snapshot a date with the current rules:** Nettable Rules › "Re-snapshot latest date now" (admins), or
  `databricks jobs run-now <daily-job-id> --json '{"job_parameters":{"snapshot_date":"YYYY-MM-DD","skip_landing":"true"}}'`.
- **Pause the daily schedule:** set the bundle var `daily_pause_status=PAUSED` and redeploy.
- **Refresh the app's fallback snapshot after data changes:** `.venv/bin/python scripts/export_snapshot.py -p DEFAULT`, then a code-only deploy.
- **Rule changes:** any signed-in user proposes a change with a reason. Admins approve or reject; with
  `require_second_approver=true` the requester cannot approve their own change. Approval bumps the version. The change applies
  from the next snapshot, or from a re-snapshot of the latest date.
- **Admins:** the deployer is an admin automatically. Admins grant and revoke admin for any email in Admin › App admins.

## 7. Found and fixed during the build

| Issue | Fix |
|---|---|
| TRIGGERED synced-table freshness check waited for `last_sync` to advance, which never happens on a no-op update | Fresh = synced Delta version ≥ the source's latest data-changing commit AND the started update COMPLETED |
| Daily job with `skip_landing=true` excluded every downstream task | `rules_sync` depends on both branches with `run_if: AT_LEAST_ONE_SUCCESS` |
| The daily-path test built a snapshot for the next calendar day (2026-12-10) | Removed it from bronze, silver and gold and rebuilt 2026-12-09; the 06:00 UTC schedule builds each new day |
| JDE stores alpha names in upper case, so a name search for the cross-ERP customer missed one ERP | Search and e2e are case-insensitive; global ids drive sibling matching |

## 8. Contract deviations (accepted)

- `dim_erp_source` is a table rebuilt each run, not a view, so it can be synced to Lakebase.
- `ref_source_status_map` also maps the location rules (`ORA_SUBINV_AVAILABILITY 2`, `SAP_SLOC_MRP_INDICATOR 2` → NON_NETTABLE_LOCATION), so location nettability is data, not code.
- Nettable % is value-weighted: quantities in EA, KG and M don't add.
- FX uses the latest rate up to 7 days before the snapshot date.
- rules_sync `effective_from` = the later of the run date and the latest existing effective_from, so a backfill never restates history.
- Only the integrity checks (reconciliation, WIP reconciliation, duplicate grain, status sum) fail a build. Completeness and mapping problems are reported in DQ and do not fail it.
- Oracle extracts carry no org type or country, so `dim_org` derives org type from the org name and leaves Oracle country null. `customer_type` is derived from the customer name.

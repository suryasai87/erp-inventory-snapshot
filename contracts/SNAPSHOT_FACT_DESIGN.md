# Multi-ERP Inventory Snapshot — fact design (single source of truth)

**User story.** As an Inventory User, I want Inventory on Hand and Nettable Inventory of Finished Goods (FG),
Raw Material (RM) and Work in Process (WIP) for six ERPs — JDE APAC, Oracle INTL, SAP S4, JD Edwards Americas 9.0,
JD Edwards EMEA 9.1 and Oracle Americas — as a **daily snapshot fact at Customer × Item**.

Everything below is the contract the pipeline (`src/pipeline`), the generator/oracle (`src/synth`), the app
(`app/backend`) and the tests implement. Column-level detail lives in `model/sources.yml` (bronze) and
`model/warehouse.yml` (silver / gold / reference). Change those files, not copies.

---

## 1. Source systems (six ERP instances, three platform families)

| `source_system` | Instance | Platform family | Release | Region | Orgs (code → currency) |
|---|---|---|---|---|---|
| `JDE_APAC`  | JD Edwards APAC        | `JDE_E1`     | 9.2   | APAC     | AU10 AUD, JP10 JPY, SG10 SGD, CN10 CNY |
| `JDE_AMER`    | JD Edwards Americas 9.0     | `JDE_E1`     | 9.0   | Americas | M10 USD (DC), M20 USD (plant) |
| `JDE_EMEA`    | JD Edwards EMEA 9.1     | `JDE_E1`     | 9.1   | EMEA     | F10 EUR, N10 EUR, U10 GBP |
| `ORA_INTL`  | Oracle International   | `ORACLE_EBS` | R12.2 | EMEA     | IE1 EUR, DE1 EUR, CH1 CHF, UK1 GBP |
| `ORA_AMER` | Oracle Americas           | `ORACLE_EBS` | R12.2 | Americas | OUS USD (plant), ODC USD (DC), OCA CAD |
| `SAP_S4`    | SAP S/4HANA            | `SAP_S4`     | 2023  | Global   | plants 1000 USD, 2000 EUR, 3000 JPY, 4000 BRL |

**Assumption (stated to the user):** "JD Edwards Americas 9.0 / JD Edwards EMEA 9.1" are JD Edwards EnterpriseOne 9.0 and 9.1
instances. Three instances therefore share the JDE adapter; per-instance differences (data-dictionary decimals,
codes) live in `ref_source_system`, never in code. If an instance turns out to be another platform, only its
bronze adapter changes — silver and gold are platform-neutral.

Reporting currency is **USD**. Each org has a functional currency; values convert at the snapshot date's rate
(`ref_fx_rate_daily`).

---

## 2. The fact: `erp_inv_gold.fact_inventory_snapshot_daily`

**Type:** periodic snapshot (Kimball), one partition per `snapshot_date`, history immutable.

**Grain (primary key):** `snapshot_date × source_system × customer_key × item_key × inventory_category`

Why each part:
- `source_system` — item and customer numbers are only unique inside one ERP. Cross-ERP rollups use the
  conformed `global_item_id` / `global_customer_id` attributes (governed cross-references), not the key.
- `customer_key` — who holds the stock. Customer-consigned (field) inventory at a hospital resolves to that
  customer; company-held stock (plants, DCs) resolves to one member per ERP: `<SRC>|INTERNAL`
  ("Company-held (internal)"). A consignment location whose customer cannot be resolved goes to
  `<SRC>|UNRESOLVED` and raises a DQ warning — it is never silently dropped.
- `item_key` — `<SRC>|<source item id>` (JDE short item `IMITM`, Oracle `inventory_item_id`, SAP `MATNR`
  without leading zeros).
- `inventory_category` — `FG` / `RM` / `WIP`. Stock rows take the item's governed category
  (`ref_item_category_map`). **Open production / work orders** add a `WIP` row for the order's assembly item
  (quantity still in process), so one item can carry an `FG` row (finished stock) *and* a `WIP` row (on open
  orders) on the same day — which is why category is part of the grain.

**Measures** (all in the item's primary UOM; values in USD at the snapshot-date rate):

| Column | Definition |
|---|---|
| `on_hand_qty` | Σ owned quantity in every stock status (WIP rows: quantity in process) |
| `nettable_qty` | Σ quantity whose (source, holding type, stock status) is nettable under the governed rule version in force |
| `non_nettable_qty` | `on_hand_qty − nettable_qty` |
| `available_qty` … `wip_in_process_qty` | one column per conformed stock status (§3) — they sum to `on_hand_qty` |
| `expiring_30d_qty` | nettable quantity in lots expiring in `(snapshot_date, snapshot_date + 30]` |
| `on_hand_value_usd`, `nettable_value_usd`, `non_nettable_value_usd` | quantity × standard unit cost (local) × FX(snapshot_date) |
| `lot_count` | distinct lots in the row |
| `position_count` | atomic silver positions rolled into the row |

**Attributes carried on the row (as of the snapshot, so history keeps its original classification):**
`holding_type` (`CUSTOMER_CONSIGNMENT` / `INTERNAL`), `global_item_id`, `global_customer_id`,
`uom`, `rule_version`, `effective_extract_date`, `is_carried_forward`, `run_id`, `_loaded_at`.

**Semi-additivity.** Quantities and values add across ERPs, customers, items and categories, but **not across
dates**. Every consumer filters one `snapshot_date` (or takes period-end / period-average). The metric view and
the app enforce this.

---

## 3. Stock status and the nettable definition

Every atomic quantity slice gets exactly one conformed `stock_status` (first match in precedence order):

| Precedence | `stock_status` | JDE E1 | Oracle EBS | SAP S/4 |
|---|---|---|---|---|
| 1 | `EXPIRED` | lot `IOMMEJ` (Julian) < snapshot | `MTL_LOT_NUMBERS.expiration_date` < snapshot | `MCH1.VFDAT` < snapshot |
| 2 | `BLOCKED` | lot status `R` (rejected), `M` (MRB) | material status *Quarantine* | `SPEME` / `CSPEM` |
| 3 | `HOLD` | lot status `H` | material status *QA Hold* | — |
| 4 | `QUALITY_INSPECTION` | lot status `Q`, `I` | material status *Inspection* | `INSME` / `CINSM` / `KUINS` |
| 5 | `RESTRICTED` | — | — | `EINME` / `CEINM` / `KUEIN` |
| 6 | `RETURNS` | — | — | `RETME` / `CRETM` |
| 7 | `IN_TRANSIT` | — | — | `UMLME` / `CUMLM` (stock in transfer) |
| 8 | `NON_NETTABLE_LOCATION` | — | subinventory `availability_type = 2` | storage location `MARD.DISKZ = '2'` (excluded from MRP) |
| 9 | `AVAILABLE` | lot status blank | status *Active*, nettable subinventory | `LABST` / `CLABS` / `KULAB` |
| — | `WIP_IN_PROCESS` | open `F4801` work orders | open `WIP_DISCRETE_JOBS` | open `AFPO` items of released `AUFK` orders |

Source code → status mapping is data (`ref_source_status_map`), seeded from each ERP's own code lists
(JDE UDC 41/L, Oracle `MTL_MATERIAL_STATUSES`, SAP stock-type columns).

**Nettable inventory** = owned, usable stock the business counts as supply for netting demand (MRP-nettable).
It is decided by the **governed rule** `ref_nettable_rule (source_system, holding_type, stock_status) → is_nettable`,
versioned. Default rule version 1: `AVAILABLE` is nettable for both holding types; every other status is not.
Business owners change rules in the app (propose → impact preview → approve); a change applies from the next
snapshot (or an explicit rebuild of the latest date). **Past snapshots are never re-stated** — each row records
the `rule_version` it was computed with.

**Excluded from on-hand entirely** (reported in DQ, never in the fact): vendor-owned consigned stock
(Oracle `is_consigned = 1`). SAP vendor special stock is not extracted.

---

## 4. Conformance per platform (bronze → `erp_inv_silver.inv_position_daily`)

Silver is the atomic snapshot: one row per `snapshot_date × source_system × org × location × item × lot ×
stock_status (× customer)`, quantity in primary UOM, with lot expiry, unit cost, currency, FX and USD value.

### JDE E1 (JDE_APAC, JDE_AMER, JDE_EMEA)
- On hand: `F41021.LIPQOH` per `LIITM × LIMCU × LILOCN × LILOTN`; lot status from `F4108.IOLOTS` (lot master)
  when the lot exists, else `F41021.LILOTS`.
- **Implied decimals:** JDE stores numbers without a decimal point. Quantity = `LIPQOH / 10^qty_decimals`
  (per instance, `ref_source_system.qty_decimals`: JDE_EMEA = 2, others 0). Unit cost = `COUNCS / 10^4`.
- **Julian dates:** `CYYDDD` → `date_add(make_date(1900 + floor(j/1000), 1, 1), j % 1000 − 1)`; 0 = no expiry.
- **Business unit:** `MCU` is right-justified CHAR(12) — always `trim()` before joining.
- Customer: consignment branch plants have `F0006.MCRP01 = 'CSG'` and `F0006.MCAN8` = customer address number
  (`F0101` with `ABAT1 = 'C'`, country from `F0116`). Other branches → INTERNAL.
- Cost: `F4105` ledger `07` (standard). Cost level 2 (item × branch) when present, else cost level 1
  (item, blank `COMCU`). Currency: branch company `F0006.MCCO` → `F0010.CCCRCD`.
- Category: `F4101.IMGLPT` (G/L class) via `ref_item_category_map`.
- WIP: `F4801` with `WASRST < '90'` (open): in process = `(WAUORG − WASOQS − WASOCN) / 10^qty_decimals`, floor 0.
- Negative on-hand (backflush timing) is kept as-is in on-hand, counted as nettable only if its status is
  nettable, and flagged by DQ `negative_on_hand`.

### Oracle EBS (ORA_INTL, ORA_AMER)
- On hand: `MTL_ONHAND_QUANTITIES_DETAIL.primary_transaction_quantity` per item × org × subinventory × locator × lot;
  rows with `is_consigned = 1` (vendor-owned) are excluded and counted in DQ.
- Status: lot material status (`MTL_LOT_NUMBERS.status_id`) overrides the subinventory status
  (`MTL_SECONDARY_INVENTORIES.status_id`); statuses map through `MTL_MATERIAL_STATUSES_B.status_code`.
  Subinventory `availability_type = 2` → `NON_NETTABLE_LOCATION` (when no higher-precedence status applies).
- Customer: consignment subinventories carry DFF `attribute2 = 'CONSIGNMENT'` and `attribute1` = customer
  account number → `HZ_CUST_ACCOUNTS` → `HZ_PARTIES`. `attribute1` null on a consignment subinventory →
  `UNRESOLVED`.
- Cost: `CST_ITEM_COSTS` with `cost_type_id = 1` (Frozen). Currency: `ORG_ORGANIZATION_DEFINITIONS.set_of_books_id`
  → `GL_LEDGERS.currency_code`.
- Category: `MTL_SYSTEM_ITEMS_B.item_type` via the map (`FG`, `K` → FG; `P` → RM; `SA` → WIP).
- WIP: `WIP_DISCRETE_JOBS` with `status_type IN (3 Released, 6 On Hold)`:
  `start_quantity − quantity_completed − quantity_scrapped`, floor 0.

### SAP S/4HANA (SAP_S4)
- **Batch rule (double-count trap):** for batch-managed material/plant (`MARC.XCHPF = 'X'`) take stock from
  `MCHB` (batch level); otherwise from `MARD`. `MARD` already contains the batch totals, so summing both doubles it.
- Stock-type columns unpivot to statuses: `LABST/CLABS` AVAILABLE, `INSME/CINSM` QUALITY_INSPECTION,
  `SPEME/CSPEM` BLOCKED, `EINME/CEINM` RESTRICTED, `RETME/CRETM` RETURNS, `UMLME/CUMLM` IN_TRANSIT; storage
  location `MARD.DISKZ = '2'` turns AVAILABLE into NON_NETTABLE_LOCATION.
- Customer consignment: `MSKU` with `SOBKZ = 'W'`, `KUNNR` → `KNA1`; `KULAB` AVAILABLE, `KUINS`
  QUALITY_INSPECTION, `KUEIN` RESTRICTED. (`MARD`/`MCHB` hold no special stock, so no overlap with `MSKU`.)
- `MATNR` is CHAR(40) with leading zeros for numeric numbers — strip them (ALPHA conversion) for the item id;
  `KUNNR` likewise.
- Cost: `MBEW` — `STPRS / PEINH` when `VPRSV = 'S'`, else `VERPR / PEINH` (**price unit**). Currency:
  `T001K.BWKEY = WERKS` → `T001.WAERS`.
- Category: `MARA.MTART` via the map (`FERT`, `HAWA`, custom `ZIMP` → FG; `ROH`, `VERP` → RM; `HALB` → WIP).
- WIP: `AFPO` joined to `AUFK` where `AUTYP = '10'`, `PHAS1 = 'X'`, `PHAS2 = ''`, `PHAS3 = ''`, `LOEKZ = ''`:
  `PSMNG − WEMNG − PSAMG`, floor 0. (Simplification of the `JEST` REL/TECO/CLSD statuses; noted in docs.)

---

## 5. Daily load (Lakeflow Job, serverless)

`erp-inventory-snapshot-daily` runs once a day for `snapshot_date` (default: today, UTC); the setup job runs the
same steps set-based over the whole history window.

1. **land** — the day's ERP extracts land in bronze (demo: deterministic generator; production: Lakeflow
   Connect / ERP extract). Every extract records a row in `erp_inv_bronze.extract_manifest`.
2. **rules_sync** — read the approved governed rules from Lakebase (`erpinv_app.nettable_rule`) and append any
   new version to UC `ref_nettable_rule` (history kept).
3. **conform** — `INSERT INTO silver.inv_position_daily REPLACE WHERE snapshot_date BETWEEN :start AND :end`.
   Per source and date the **effective extract** is the latest `extract_date ≤ snapshot_date` within
   `max_carry_forward_days` (3). Older than that → no rows, status `MISSING`. Effective < snapshot → rows marked
   `is_carried_forward`.
4. **snapshot** — aggregate silver to the fact grain with the rule version in force:
   `INSERT INTO gold.fact_inventory_snapshot_daily REPLACE WHERE snapshot_date BETWEEN :start AND :end`.
   Re-running a date replaces exactly that date — idempotent, no duplicates.
5. **dq** — write `snapshot_load_audit` (date × source) and `dq_check_result`; reconciliation compares
   source-native bronze totals with fact totals per source/date (must be 0 difference).
6. **serve** — refresh the Lakebase synced tables; the app reads them.

Dimensions (`dim_item`, `dim_customer`, `dim_org`, `dim_erp_source`, `dim_stock_status`, `dim_date`) are type-1
current views of the latest extract; the fact row carries the as-of category and global ids.

## 6. Data quality checks (per snapshot_date × source)

| Check | Severity | Rule |
|---|---|---|
| `extract_completeness` | FAIL if MISSING, WARN if CARRIED_FORWARD | effective extract present and fresh |
| `bronze_fact_reconciliation` | FAIL | Σ source-native on-hand (incl. SAP batch rule, JDE decimals) − Σ fact `on_hand_qty` (stock rows) = 0 |
| `wip_reconciliation` | FAIL | Σ open-order in-process − Σ fact `wip_in_process_qty` = 0 |
| `unmapped_category` | FAIL | 0 positions with no category mapping |
| `unresolved_customer` | WARN | consignment positions without a resolvable customer (count, qty) |
| `negative_on_hand` | WARN | positions with qty < 0 |
| `vendor_owned_excluded` | INFO | vendor-owned qty excluded |
| `duplicate_grain` | FAIL | 0 duplicate fact keys |
| `status_sum` | FAIL | Σ status columns = `on_hand_qty` on every row |

## 7. Serving (Lakebase) and governance

- Synced tables (UC → Lakebase schema `erp_inv_serving`): fact, the daily aggregate, latest atomic positions,
  dims, audit, DQ results, reference maps.
- App-native Lakebase schema `erpinv_app`: `nettable_rule` (authoritative governed rules), `rule_change_request`,
  `app_admin`, `audit_event`. Created and seeded by the setup job (project owner); the app SP gets read/write.
- The app never writes UC. Rules flow Lakebase → `rules_sync` → UC → snapshot.

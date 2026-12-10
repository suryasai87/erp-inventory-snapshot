# Synthetic data spec (generator `src/synth/`)

Enterprise: an orthopaedics / extremities medtech ("Orthova Medical (synthetic)"). All names, hospitals, items and
numbers are synthetic. No real customer data. Never use a real company name for the enterprise or hospitals.

## Determinism
- One seeded simulation (`numpy.random.default_rng(20261209)`) starting at `SIM_START = 2026-09-11`.
- `generate(start_date, end_date)` returns the bronze extracts for every date in the window. Day *N* depends only on
  the seed and days < *N*: re-running any window gives identical rows (the daily job simulates from SIM_START up to the
  requested date and emits only that date).
- History window installed by the setup job: **2026-09-11 … 2026-12-09 (90 days)**. The daily job continues after it.
- Pure Python + numpy + pandas (serverless env 5: numpy 2.1, pandas 2.2). The same code runs locally for tests.
- Committed calibration golden: `tests/data/golden_counts.json` (row counts per bronze table for the full window,
  totals per source × category on 2026-12-09). The generator must reproduce it bit-for-bit on macOS and Linux:
  avoid platform-dependent float formatting, sort before emitting, and round quantities before encoding.

## Truth and encoding
The generator keeps a **truth state**: conformed slices (source, org, location, item, lot, status, customer, qty
in primary UOM, cost, currency). Each day it emits the truth in the source's own encoding (§ model/sources.yml).
`src/synth/oracle.py` computes the expected fact for a date **directly from truth** (no SQL, no bronze). `verify.py` compares the
live gold fact to the oracle. The oracle must NOT reuse the pipeline's decoding code.

## Volumes (per day, ±10 %)
| Source | Items | Customers (consignment) | Orgs | Internal lots/item/org | WIP orders open |
|---|---|---|---|---|---|
| JDE_APAC  | 220 | 45 | 4 | 1–3 | 35 |
| JDE_AMER    | 260 | 70 | 2 | 1–3 | 45 |
| JDE_EMEA    | 160 | 35 | 3 | 1–3 | 20 |
| ORA_INTL  | 240 | 55 | 4 | 1–3 | 40 |
| ORA_AMER | 320 | 90 | 3 | 1–3 | 60 |
| SAP_S4    | 300 | 75 | 4 | 1–3 | 55 |

- Global catalog ~520 items (`GI-10001…`), each ERP carries a subset with its own numbers (`ref_item_xref`).
  Category mix ≈ FG 60 % (implants, instruments, kits), RM 25 % (titanium/cobalt-chrome bar, UHMWPE, packaging),
  WIP 15 % (machined unfinished, unsterilized components).
- Global customers ~300 (`GC-00001…`): hospitals, ASCs, a few distributors; ~15 % appear in two or more ERPs.
- Each consignment customer holds 12–35 FG items (qty 1–12, 1–3 lots); internal orgs hold ~70 % of the source's
  items (FG 20–600, RM 50–5,000 in KG/M/EA, WIP 10–300).
- Fact ≈ 10–12k rows per day; ≈ 1.0M over 90 days. Silver ≈ 35–45k positions/day.
- Daily dynamics: consignment consumption (surgeries) + replenishment, internal receipts/issues, QI releases within
  2–6 days, lots age toward expiry, WIP orders progress and complete, ~0.3 % of positions change status per day.
- Standard costs: FG implants 150–4,500 USD-equivalent, instruments 40–900, RM 2–120 per UOM, WIP 30–1,500;
  converted to the org's local currency. FX: daily random walk ±0.3 %/day around base rates
  (AUD 0.66, JPY 0.0067, SGD 0.74, CNY 0.14, EUR 1.08, GBP 1.27, CHF 1.13, CAD 0.73, BRL 0.19).

## Encoding traps (each must be decoded by silver and proven by a test)
| # | Trap | Where |
|---|---|---|
| T1 | `MCU` right-justified CHAR(12) | all JDE |
| T2 | quantity implied decimals = 2 (`LIPQOH`, `WAUORG/WASOQS/WASOCN` × 100) | JDE_EMEA only |
| T3 | unit cost `COUNCS` × 10,000; cost level 1 (blank `COMCU`) for consignment branches | all JDE |
| T4 | Julian `IOMMEJ` CYYDDD, 0 = no expiry | all JDE |
| T5 | batch-managed materials in BOTH `MARD` (totals) and `MCHB` (batches) | SAP_S4 (~60 % of materials) |
| T6 | `MATNR` / `KUNNR` / `AUFNR` with leading zeros | SAP_S4 |
| T7 | `MBEW.PEINH` = 10 or 100 for low-value RM | SAP_S4 |
| T8 | lot status overrides subinventory status | Oracle |
| T9 | vendor-owned rows (`is_consigned = 1`) | ORA_AMER RM |
| T10 | storage location `RT01` with `DISKZ = '2'` | SAP_S4 |

## Planted stories (dates fixed; `verify.py` asserts each)
| ID | Story | Assertion |
|---|---|---|
| S1 | **Missing extract** — JDE_AMER has no extract on 2026-11-21 | audit status CARRIED_FORWARD (effective 2026-11-20), fact rows identical in qty to 2026-11-20, `is_carried_forward` true |
| S2 | **Quarantine** — ORA_INTL lots of the "hip stem" family go to *Quarantine* on 2026-11-25, released 2026-12-04 | ORA_INTL FG `blocked_qty` > 0 on 11-25…12-03 and drops back on 12-04 |
| S3 | **Expiry wave** — ORA_AMER consigned sterile lots expire 2026-11-30 | `expiring_30d_qty` high in early November; `expired_qty` at customers > 0 from 11-30 until replaced (≤ 7 days) |
| S4 | **SAP double count** — batch-managed MARD + MCHB | fact SAP on-hand = oracle (± 0) and ≠ naive MARD+MCHB sum |
| S5 | **JDE decimals** — JDE_EMEA | fact JDE_EMEA on-hand = oracle; naive undivided sum is 100× |
| S6 | **Negative on hand** — JDE_AMER backflush, 6–10 internal positions < 0 daily | DQ `negative_on_hand` WARN, count in range |
| S7 | **Unresolved customer** — 2 ORA_AMER consignment subinventories with `attribute1` null | rows on `ORA_AMER|UNRESOLVED`, DQ WARN |
| S8 | **Cross-ERP customer** — "Northlake Health System" (GC-00001) in ORA_AMER, JDE_AMER and SAP_S4 | 3 customer_keys share `global_customer_id` GC-00001 |
| S9 | **Custom material type** — SAP `ZIMP` mapped to FG | 0 unmapped; ZIMP items land in FG |
| S10 | **Non-nettable storage location** — SAP `RT01` | `non_nettable_location_qty` > 0 for SAP_S4 internal |
| S11 | **Vendor-owned excluded** — ORA_AMER | DQ `vendor_owned_excluded` INFO > 0; not in fact |
| S12 | **QI inbound** — JDE_APAC RM receipts land with lot status `Q`, released 2–6 days later | JDE_APAC RM `quality_inspection_qty` > 0 every day |

## Calibration targets on 2026-12-09 (all ERPs)
- On-hand value ≈ 180–260 M USD; nettable share 82–92 %; FG ≈ 70–80 % of value; consignment ≈ 35–50 % of FG value.
- Every source × category has rows on every day except S1's carried-forward day (rows present, flagged).

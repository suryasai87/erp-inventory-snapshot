// Fixture responses shaped exactly like contracts/api.md (Orthova Medical, synthetic). Values follow the planted
// stories of contracts/synthetic_spec.md: S1 JDE_AMER carried forward on 2026-11-21, S7 ORA_AMER|UNRESOLVED,
// S8 Northlake Health System (GC-00001) in ORA_AMER, JDE_AMER and SAP_S4, S10 SAP RT01 non-nettable location.
import type {
  AdminEntry, AuditEvent, AuditRow, CustomerDetail, CustomerList, DqChecks, ItemDetail, ItemList, JobRun, Me, Meta, Overview,
  PlatformResources, Rule, RuleRequest, RulesResponse, RuleVersion, SnapshotPage, SnapshotRowDetail, Source, Trend, WorkspaceUsers,
} from "../../lib/types";

export const LATEST = "2026-12-09";
export const S1_DATE = "2026-11-21";

export const SRC_LAKEBASE: Source = { tier: "lakebase", detail: "Lakebase serving (erp_inv_serving)", as_of: LATEST };
export const SRC_WAREHOUSE: Source = { tier: "warehouse", detail: "Lakebase unavailable (connection timeout) — read UC gold via the SQL warehouse", as_of: LATEST };
export const SRC_SNAPSHOT: Source = { tier: "snapshot", detail: "Lakebase and the warehouse are unavailable — shipped snapshot (latest date + 90-day aggregates)", as_of: LATEST };

const day = (start: string, n: number) => { const d = new Date(`${start}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
export const DATES = Array.from({ length: 90 }, (_, i) => day("2026-09-11", i));

export const ME_ADMIN: Me = { email: "inventory.lead@example.org", is_admin: true, admin_source: "deployer" };
export const ME_USER: Me = { email: "supply.planner@example.org", is_admin: false, admin_source: null };

export const STOCK_STATUSES = [
  { stock_status: "EXPIRED", precedence: 1, label: "Expired lot", fact_column: "expired_qty" },
  { stock_status: "BLOCKED", precedence: 2, label: "Blocked / quarantine / MRB", fact_column: "blocked_qty" },
  { stock_status: "HOLD", precedence: 3, label: "Quality hold", fact_column: "hold_qty" },
  { stock_status: "QUALITY_INSPECTION", precedence: 4, label: "In quality inspection", fact_column: "quality_inspection_qty" },
  { stock_status: "RESTRICTED", precedence: 5, label: "Restricted use", fact_column: "restricted_qty" },
  { stock_status: "RETURNS", precedence: 6, label: "Blocked returns", fact_column: "returns_qty" },
  { stock_status: "IN_TRANSIT", precedence: 7, label: "Stock in transfer", fact_column: "in_transit_qty" },
  { stock_status: "NON_NETTABLE_LOCATION", precedence: 8, label: "Non-nettable location", fact_column: "non_nettable_location_qty" },
  { stock_status: "AVAILABLE", precedence: 9, label: "Available (unrestricted)", fact_column: "available_qty" },
  { stock_status: "WIP_IN_PROCESS", precedence: 10, label: "In process on open orders", fact_column: "wip_in_process_qty" },
];

export const META: Meta = {
  latest_date: LATEST,
  dates: DATES,
  sources: [
    { source_system: "JDE_APAC", source_name: "JD Edwards APAC", platform: "JDE_E1", release: "9.2", region: "APAC", latest_extract_date: LATEST, sort_order: 1 },
    { source_system: "JDE_AMER", source_name: "JD Edwards Americas 9.0", platform: "JDE_E1", release: "9.0", region: "Americas", latest_extract_date: LATEST, sort_order: 2 },
    { source_system: "JDE_EMEA", source_name: "JD Edwards EMEA 9.1", platform: "JDE_E1", release: "9.1", region: "EMEA", latest_extract_date: LATEST, sort_order: 3 },
    { source_system: "ORA_INTL", source_name: "Oracle International", platform: "ORACLE_EBS", release: "R12.2", region: "EMEA", latest_extract_date: LATEST, sort_order: 4 },
    { source_system: "ORA_AMER", source_name: "Oracle Americas", platform: "ORACLE_EBS", release: "R12.2", region: "Americas", latest_extract_date: LATEST, sort_order: 5 },
    { source_system: "SAP_S4", source_name: "SAP S/4HANA", platform: "SAP_S4", release: "2023", region: "Global", latest_extract_date: LATEST, sort_order: 6 },
  ],
  categories: ["FG", "RM", "WIP"],
  holding_types: ["CUSTOMER_CONSIGNMENT", "INTERNAL"],
  stock_statuses: STOCK_STATUSES,
  rule_version: 2,
  source: SRC_LAKEBASE,
};

export const RESOURCES: PlatformResources = {
  groups: [
    { title: "Lakebase", links: [
      { label: "Project erp-inventory-snapshot", url: "https://workspace.example.org/lakebase/projects/erp-inventory-snapshot", kind: "lakebase_project" },
      { label: "Schema erp_inv_serving", url: "", kind: "postgres_schema" },
    ] },
    { title: "Unity Catalog", links: [
      { label: "main.erp_inv_gold", url: "https://workspace.example.org/explore/data/main/erp_inv_gold", kind: "schema" },
    ] },
    { title: "Jobs", links: [
      { label: "erp-inventory-snapshot-daily", url: "https://workspace.example.org/jobs/123", kind: "job" },
    ] },
  ],
  note: "Opening a link uses your own permissions.",
};

const ERPS = ["JDE_APAC", "JDE_AMER", "JDE_EMEA", "ORA_INTL", "ORA_AMER", "SAP_S4"];
const CATS = ["FG", "RM", "WIP"];
const BASE: Record<string, number> = { JDE_APAC: 28e6, JDE_AMER: 41e6, JDE_EMEA: 19e6, ORA_INTL: 33e6, ORA_AMER: 52e6, SAP_S4: 47e6 };
const SHARE: Record<string, number> = { FG: 0.74, RM: 0.16, WIP: 0.1 };

export const OVERVIEW: Overview = {
  date: LATEST,
  kpis: {
    on_hand_value_usd: 220_000_000, nettable_value_usd: 192_500_000, non_nettable_value_usd: 27_500_000, nettable_pct: 0.875,
    on_hand_qty: 1_843_220.5, nettable_qty: 1_604_118.25, expiring_30d_qty: 1_284, customers: 376, items: 1_412, rows: 11_208,
  },
  matrix: ERPS.flatMap((e) => CATS.map((c) => {
    const on = Math.round(BASE[e] * SHARE[c]);
    const p = c === "WIP" ? 0 : e === "ORA_INTL" && c === "FG" ? 0.81 : 0.92;
    return { source_system: e, category: c, on_hand_qty: on / 100, nettable_qty: (on * p) / 100, on_hand_value_usd: on, nettable_value_usd: Math.round(on * p), nettable_pct: p };
  })),
  by_status: [
    { stock_status: "AVAILABLE", label: "Available (unrestricted)", qty: 1_604_118.25, value_usd_est: 192_500_000 },
    { stock_status: "QUALITY_INSPECTION", label: "In quality inspection", qty: 18_220, value_usd_est: 6_400_000 },
    { stock_status: "WIP_IN_PROCESS", label: "In process on open orders", qty: 9_800, value_usd_est: 11_200_000 },
    { stock_status: "EXPIRED", label: "Expired lot", qty: 312, value_usd_est: 820_000 },
    { stock_status: "BLOCKED", label: "Blocked / quarantine / MRB", qty: 2_140, value_usd_est: 4_900_000 },
    { stock_status: "NON_NETTABLE_LOCATION", label: "Non-nettable location", qty: 5_100, value_usd_est: 2_100_000 },
    { stock_status: "RESTRICTED", label: "Restricted use", qty: 640, value_usd_est: 380_000 },
    { stock_status: "RETURNS", label: "Blocked returns", qty: 210, value_usd_est: 150_000 },
    { stock_status: "IN_TRANSIT", label: "Stock in transfer", qty: 1_900, value_usd_est: 1_550_000 },
    { stock_status: "HOLD", label: "Quality hold", qty: 0, value_usd_est: 0 },
  ],
  by_holding: [
    { holding_type: "CUSTOMER_CONSIGNMENT", on_hand_value_usd: 71_000_000, nettable_value_usd: 66_300_000 },
    { holding_type: "INTERNAL", on_hand_value_usd: 149_000_000, nettable_value_usd: 126_200_000 },
  ],
  freshness: ERPS.map((e) => ({ source_system: e, status: "OK", effective_extract_date: LATEST })),
  source: SRC_LAKEBASE,
};

/** The S1 day: JDE_AMER has no extract and is carried forward from 2026-11-20. */
export const OVERVIEW_S1: Overview = {
  ...OVERVIEW,
  date: S1_DATE,
  freshness: ERPS.map((e) => (e === "JDE_AMER" ? { source_system: e, status: "CARRIED_FORWARD", effective_extract_date: "2026-11-20" } : { source_system: e, status: "OK", effective_extract_date: S1_DATE })),
};

export const OVERVIEW_EMPTY: Overview = {
  date: "2026-06-01",
  kpis: { on_hand_value_usd: 0, nettable_value_usd: 0, non_nettable_value_usd: 0, nettable_pct: null, on_hand_qty: 0, nettable_qty: 0, expiring_30d_qty: 0, customers: 0, items: 0, rows: 0 },
  matrix: [], by_status: [], by_holding: [], freshness: [],
  source: { ...SRC_SNAPSHOT, detail: "2026-06-01 is outside the shipped snapshot (latest date + 90-day aggregates only)" },
};

const TREND_DATES = ["2026-11-19", "2026-11-20", S1_DATE, "2026-11-22", "2026-11-23"];
export const TREND: Trend = {
  series: TREND_DATES.map((d, i) => ({
    date: d, on_hand_qty: 1_800_000 + i * 5_000, nettable_qty: 1_570_000 + i * 4_000, on_hand_value_usd: 214e6 + i * 1e6,
    nettable_value_usd: 187e6 + i * 0.9e6, non_nettable_value_usd: 27e6 + i * 0.1e6, carried_forward: d === S1_DATE,
  })),
  by_source: TREND_DATES.flatMap((d, i) => ERPS.map((e) => ({ date: d, source_system: e, on_hand_value_usd: BASE[e] + i * 1e5, nettable_value_usd: BASE[e] * 0.88 }))),
  source: SRC_LAKEBASE,
};

export const NORTHLAKE_ORA = "ORA_AMER|40017";
export const NORTHLAKE_JDE = "JDE_AMER|10388";
export const NORTHLAKE_SAP = "SAP_S4|300125";

const factRow = (o: Partial<SnapshotPage["rows"][number]>): SnapshotPage["rows"][number] => ({
  snapshot_date: LATEST, source_system: "ORA_AMER", customer_key: NORTHLAKE_ORA, item_key: "ORA_AMER|88412", inventory_category: "FG",
  holding_type: "CUSTOMER_CONSIGNMENT", global_customer_id: "GC-00001", global_item_id: "GI-10042", uom: "EA",
  on_hand_qty: 14, nettable_qty: 11, non_nettable_qty: 3, available_qty: 11, non_nettable_location_qty: 0, quality_inspection_qty: 0, hold_qty: 0,
  blocked_qty: 0, expired_qty: 3, restricted_qty: 0, returns_qty: 0, in_transit_qty: 0, wip_in_process_qty: 0, expiring_30d_qty: 4,
  on_hand_value_usd: 25_200, nettable_value_usd: 19_800, non_nettable_value_usd: 5_400, lot_count: 3, position_count: 4, rule_version: 2,
  effective_extract_date: LATEST, is_carried_forward: false, run_id: "run-20261209", _loaded_at: "2026-12-09T06:41:12Z",
  customer_name: "Northlake Health System — Main OR", item_number: "OK-HS-1204", item_description: "Hip stem, cementless, size 4",
  franchise: "Hip", source_name: "Oracle Americas", ...o,
});

export const SNAPSHOT: SnapshotPage = {
  date: LATEST, total: 1_234, page: 1, page_size: 50,
  totals: { on_hand_qty: 51_204.5, nettable_qty: 46_880.25, non_nettable_qty: 4_324.25, on_hand_value_usd: 18_400_000, nettable_value_usd: 16_950_000 },
  rows: [
    factRow({}),
    factRow({ source_system: "SAP_S4", customer_key: "SAP_S4|INTERNAL", item_key: "SAP_S4|71002", holding_type: "INTERNAL", global_customer_id: null, global_item_id: "GI-10311",
      inventory_category: "RM", uom: "KG", on_hand_qty: 812.5, nettable_qty: 640, non_nettable_qty: 172.5, available_qty: 640, non_nettable_location_qty: 172.5, expired_qty: 0,
      expiring_30d_qty: 0, on_hand_value_usd: 48_750, nettable_value_usd: 38_400, non_nettable_value_usd: 10_350, customer_name: "Company-held (internal)",
      item_number: "71002", item_description: "Titanium bar Ti-6Al-4V, 40 mm", franchise: "Raw materials", source_name: "SAP S/4HANA" }),
    factRow({ source_system: "JDE_AMER", customer_key: "JDE_AMER|INTERNAL", item_key: "JDE_AMER|20451", holding_type: "INTERNAL", global_customer_id: null, global_item_id: "GI-10107",
      inventory_category: "WIP", on_hand_qty: 60, nettable_qty: 0, non_nettable_qty: 60, available_qty: 0, wip_in_process_qty: 60, expired_qty: 0, expiring_30d_qty: 0,
      on_hand_value_usd: 21_000, nettable_value_usd: 0, non_nettable_value_usd: 21_000, effective_extract_date: "2026-12-09", customer_name: "Company-held (internal)",
      item_number: "WM-ANK-220", item_description: "Ankle talar component, unsterilized", franchise: "Extremities", source_name: "JD Edwards Americas 9.0" }),
  ],
  source: SRC_LAKEBASE,
};

export const SNAPSHOT_ROW: SnapshotRowDetail = {
  row: SNAPSHOT.rows[0],
  status_breakdown: [
    { stock_status: "AVAILABLE", label: "Available (unrestricted)", qty: 11, is_nettable: true },
    { stock_status: "EXPIRED", label: "Expired lot", qty: 3, is_nettable: false },
  ],
  history: DATES.slice(-5).map((d, i) => ({ date: d, on_hand_qty: 12 + i, nettable_qty: 10 + (i % 2) })),
  lots: [
    { org_code: "ODC", location_code: "CSG-NLK-01", lot_number: "L2611-0042", lot_expiry_date: "2026-11-30", stock_status: "EXPIRED", source_status_code: "Active", qty: 3, value_usd: 5_400 },
    { org_code: "ODC", location_code: "CSG-NLK-01", lot_number: "L2612-0107", lot_expiry_date: "2026-12-28", stock_status: "AVAILABLE", source_status_code: "Active", qty: 4, value_usd: 7_200 },
    { org_code: "ODC", location_code: "CSG-NLK-01", lot_number: "L2702-0019", lot_expiry_date: "2027-08-31", stock_status: "AVAILABLE", source_status_code: "Active", qty: 7, value_usd: 12_600 },
  ],
  lots_note: "Lots of the latest snapshot (inv_position_latest).",
  source: SRC_LAKEBASE,
};

export const SNAPSHOT_ROW_PAST: SnapshotRowDetail = {
  ...SNAPSHOT_ROW, lots: [], lots_note: "Lots are kept for the latest snapshot date only (2026-12-09); pick it to see lots.",
};

export const CUSTOMERS: CustomerList = {
  total: 3,
  rows: [
    { customer_key: NORTHLAKE_ORA, customer_name: "Northlake Health System — Main OR", source_system: "ORA_AMER", global_customer_id: "GC-00001", global_customer_name: "Northlake Health System",
      country: "US", customer_type: "HOSPITAL", items: 28, on_hand_qty: 214, nettable_qty: 196, on_hand_value_usd: 612_000, nettable_value_usd: 571_000, expiring_30d_qty: 9, expired_qty: 3 },
    { customer_key: "ORA_AMER|UNRESOLVED", customer_name: "Unresolved consignment location", source_system: "ORA_AMER", global_customer_id: null, global_customer_name: null,
      country: null, customer_type: "UNRESOLVED", items: 17, on_hand_qty: 96, nettable_qty: 96, on_hand_value_usd: 240_500, nettable_value_usd: 240_500, expiring_30d_qty: 0, expired_qty: 0 },
    { customer_key: "JDE_APAC|50221", customer_name: "Harbourview Orthopaedic Centre", source_system: "JDE_APAC", global_customer_id: "GC-00117", global_customer_name: "Harbourview Orthopaedic Centre",
      country: "AU", customer_type: "ASC", items: 14, on_hand_qty: 88, nettable_qty: 85, on_hand_value_usd: 133_400, nettable_value_usd: 129_000, expiring_30d_qty: 2, expired_qty: 0 },
  ],
  source: SRC_LAKEBASE,
};

export const CUSTOMER_DETAIL: CustomerDetail = {
  customer: { customer_key: NORTHLAKE_ORA, source_system: "ORA_AMER", source_customer_id: "40017", customer_name: "Northlake Health System — Main OR", city: "Lakeview",
    country: "US", customer_type: "HOSPITAL", global_customer_id: "GC-00001", global_customer_name: "Northlake Health System" },
  kpis: { on_hand_qty: 214, nettable_qty: 196, on_hand_value_usd: 612_000, nettable_value_usd: 571_000, expiring_30d_qty: 9, expired_qty: 3, items: 28 },
  items: [SNAPSHOT.rows[0], factRow({ item_key: "ORA_AMER|88507", item_number: "OK-KN-3310", item_description: "Knee femoral component, left, size 3", expired_qty: 0, expiring_30d_qty: 0, on_hand_value_usd: 33_000 })],
  siblings: [
    { customer_key: NORTHLAKE_JDE, customer_name: "Northlake Health System", source_system: "JDE_AMER", on_hand_qty: 61, nettable_qty: 58, on_hand_value_usd: 154_000, nettable_value_usd: 149_000 },
    { customer_key: NORTHLAKE_SAP, customer_name: "NORTHLAKE HEALTH SYS", source_system: "SAP_S4", on_hand_qty: 47, nettable_qty: 47, on_hand_value_usd: 98_200, nettable_value_usd: 98_200 },
  ],
  source: SRC_LAKEBASE,
};

export const ITEMS: ItemList = {
  total: 2,
  rows: [
    { item_key: "ORA_AMER|88412", item_number: "OK-HS-1204", item_description: "Hip stem, cementless, size 4", source_system: "ORA_AMER", inventory_category: "FG", franchise: "Hip",
      global_item_id: "GI-10042", customers: 31, on_hand_qty: 402, nettable_qty: 371, on_hand_value_usd: 723_600, nettable_value_usd: 667_800 },
    { item_key: "SAP_S4|71002", item_number: "71002", item_description: "Titanium bar Ti-6Al-4V, 40 mm", source_system: "SAP_S4", inventory_category: "RM", franchise: "Raw materials",
      global_item_id: "GI-10311", customers: 1, on_hand_qty: 3_250.75, nettable_qty: 2_900, on_hand_value_usd: 195_045, nettable_value_usd: 174_000 },
  ],
  source: SRC_LAKEBASE,
};

export const ITEM_DETAIL: ItemDetail = {
  item: { item_key: "ORA_AMER|88412", source_system: "ORA_AMER", source_item_id: "88412", item_number: "OK-HS-1204", item_description: "Hip stem, cementless, size 4",
    inventory_category: "FG", franchise: "Hip", uom: "EA", is_lot_controlled: true, global_item_id: "GI-10042" },
  kpis: { on_hand_qty: 402, nettable_qty: 371, on_hand_value_usd: 723_600, nettable_value_usd: 667_800, expiring_30d_qty: 12, customers: 31 },
  by_customer: [SNAPSHOT.rows[0]],
  global: [
    { source_system: "ORA_AMER", item_key: "ORA_AMER|88412", item_number: "OK-HS-1204", on_hand_qty: 402, nettable_qty: 371, on_hand_value_usd: 723_600 },
    { source_system: "ORA_INTL", item_key: "ORA_INTL|120044", item_number: "HS-1204-EU", on_hand_qty: 188, nettable_qty: 120, on_hand_value_usd: 331_000 },
  ],
  history: DATES.slice(-6).map((d, i) => ({ date: d, on_hand_qty: 390 + i * 2, nettable_qty: 360 + i })),
  source: SRC_LAKEBASE,
};

const auditRow = (d: string, e: string, status: string, eff: string): AuditRow => ({
  snapshot_date: d, source_system: e, effective_extract_date: eff, status, bronze_rows: 6_420, position_rows: 6_388, fact_rows: 1_870,
  on_hand_qty: 300_000, nettable_qty: 262_000, on_hand_value_usd: 36_000_000, rule_version: 2, run_id: `run-${d}`, loaded_at: `${d}T06:40:00Z`,
});
export const DQ_AUDIT = {
  rows: ["2026-11-20", S1_DATE, "2026-11-22"].flatMap((d) => ERPS.map((e) => (d === S1_DATE && e === "JDE_AMER" ? auditRow(d, e, "CARRIED_FORWARD", "2026-11-20") : auditRow(d, e, "OK", d)))),
  source: SRC_LAKEBASE,
};

export const DQ_CHECKS: DqChecks = {
  date: LATEST,
  summary: { pass: 4, warn: 2, fail: 0 },
  rows: [
    { snapshot_date: LATEST, source_system: "SAP_S4", check_name: "bronze_fact_reconciliation", severity: "FAIL", status: "PASS", observed_value: 412_880.5, expected_value: 412_880.5, detail: "MCHB for batch-managed, MARD otherwise", run_id: "run-20261209" },
    { snapshot_date: LATEST, source_system: "JDE_EMEA", check_name: "bronze_fact_reconciliation", severity: "FAIL", status: "PASS", observed_value: 98_410.25, expected_value: 98_410.25, detail: "LIPQOH / 10^2", run_id: "run-20261209" },
    { snapshot_date: LATEST, source_system: "ORA_AMER", check_name: "wip_reconciliation", severity: "FAIL", status: "PASS", observed_value: 1_820, expected_value: 1_820, detail: null, run_id: "run-20261209" },
    { snapshot_date: LATEST, source_system: "JDE_AMER", check_name: "negative_on_hand", severity: "WARN", status: "WARN", observed_value: 8, expected_value: 0, detail: "8 internal positions < 0 (backflush timing)", run_id: "run-20261209" },
    { snapshot_date: LATEST, source_system: "ORA_AMER", check_name: "unresolved_customer", severity: "WARN", status: "WARN", observed_value: 96, expected_value: 0, detail: "2 consignment subinventories without attribute1", run_id: "run-20261209" },
    { snapshot_date: LATEST, source_system: "JDE_APAC", check_name: "unmapped_category", severity: "FAIL", status: "PASS", observed_value: 0, expected_value: 0, detail: null, run_id: "run-20261209" },
  ],
  source: SRC_LAKEBASE,
};

const RATIONALE = "Default v1: only unrestricted available stock counts as supply.";
export const RULES_LIST: Rule[] = ERPS.flatMap((e) => ["CUSTOMER_CONSIGNMENT", "INTERNAL"].flatMap((h) => STOCK_STATUSES.map((s) => ({
  source_system: e, holding_type: h, stock_status: s.stock_status,
  is_nettable: s.stock_status === "AVAILABLE" || (e === "SAP_S4" && h === "INTERNAL" && s.stock_status === "IN_TRANSIT"),
  rationale: e === "SAP_S4" && h === "INTERNAL" && s.stock_status === "IN_TRANSIT" ? "Plant-to-plant transfers arrive within 2 days and are planned as supply." : RATIONALE,
  rule_version: e === "SAP_S4" && h === "INTERNAL" && s.stock_status === "IN_TRANSIT" ? 2 : 1,
  updated_by: e === "SAP_S4" && h === "INTERNAL" && s.stock_status === "IN_TRANSIT" ? "inventory.lead@example.org" : "setup",
  updated_at: "2026-12-01T10:00:00Z",
}))));

export const IMPACT = {
  snapshot_date: LATEST, delta_nettable_qty: 18_220, delta_nettable_value_usd: 6_400_000, affected_rows: 412, affected_customers: 0, affected_items: 188,
  by_category: [{ category: "RM", delta_qty: 17_900, delta_value_usd: 1_150_000 }, { category: "FG", delta_qty: 320, delta_value_usd: 5_250_000 }],
};

export const PENDING: RuleRequest = {
  request_id: 7, source_system: "JDE_APAC", holding_type: "INTERNAL", stock_status: "QUALITY_INSPECTION", proposed_is_nettable: true, current_is_nettable: false,
  base_rule_version: 2, reason: "QI releases within 2–6 days; planners already count inbound RM in inspection.", status: "PENDING",
  requested_by: "supply.planner@example.org", requested_at: "2026-12-08T15:20:00Z", decided_by: null, decided_at: null, decision_comment: null,
  impact_json: IMPACT, resulting_rule_version: null,
};

export const RULES: RulesResponse = { rule_version: 2, rules: RULES_LIST, pending: [PENDING], store: "lakebase" };
export const RULES_UNAVAILABLE: RulesResponse = { rule_version: 2, rules: RULES_LIST, pending: [], store: "unavailable" };

export const RULES_HISTORY: { versions: RuleVersion[] } = {
  versions: [
    { rule_version: 1, approved_by: "setup", approved_at: "2026-09-11T00:00:00Z", summary: "Seeded defaults: only Available is nettable", request_id: null },
    { rule_version: 2, approved_by: "inventory.lead@example.org", approved_at: "2026-12-01T10:00:00Z", summary: "SAP_S4 INTERNAL IN_TRANSIT → nettable", request_id: 3 },
  ],
};

export const REQUESTS: { rows: RuleRequest[] } = {
  rows: [
    PENDING,
    { ...PENDING, request_id: 3, source_system: "SAP_S4", stock_status: "IN_TRANSIT", status: "APPROVED", base_rule_version: 1, decided_by: "inventory.lead@example.org",
      decided_at: "2026-12-01T10:00:00Z", decision_comment: "Transfers are planned supply", resulting_rule_version: 2 },
  ],
};

export const CREATED_REQUEST: RuleRequest = {
  request_id: 8, source_system: "ORA_INTL", holding_type: "INTERNAL", stock_status: "BLOCKED", proposed_is_nettable: true, current_is_nettable: false,
  base_rule_version: 2, reason: "Quarantine of the hip-stem family is released in 9 days.", status: "PENDING", requested_by: ME_USER.email,
  requested_at: "2026-12-09T09:00:00Z", decided_by: null, decided_at: null, decision_comment: null,
  impact: { snapshot_date: LATEST, delta_nettable_qty: 2_140, delta_nettable_value_usd: 4_900_000, affected_rows: 61, affected_customers: 0, affected_items: 22,
    by_category: [{ category: "FG", delta_qty: 2_140, delta_value_usd: 4_900_000 }] },
  resulting_rule_version: null,
};

export const ADMINS: { admins: AdminEntry[] } = {
  admins: [
    { email: ME_ADMIN.email, source: "deployer", granted_by: null, granted_at: null, reason: "Deployed the app", removable: false },
    { email: "quality.owner@example.org", source: "granted", granted_by: ME_ADMIN.email, granted_at: "2026-12-02T08:00:00Z", reason: "Owns nettable-rule approvals for EMEA", removable: true },
  ],
};

export const WORKSPACE_USERS: WorkspaceUsers = { users: [{ userName: "ops.analyst@example.org", displayName: "Ops Analyst" }], source: "scim" };

export const AUDIT: { rows: AuditEvent[] } = {
  rows: [
    { event_id: 41, event_ts: "2026-12-08T15:20:00Z", actor: "supply.planner@example.org", action: "rule.request", target: "JDE_APAC|INTERNAL|QUALITY_INSPECTION", detail: { request_id: 7 } },
    { event_id: 40, event_ts: "2026-12-02T08:00:00Z", actor: ME_ADMIN.email, action: "admin.grant", target: "quality.owner@example.org", detail: { reason: "Owns nettable-rule approvals for EMEA" } },
  ],
};

export const RUNS: { runs: JobRun[] } = {
  runs: [
    { run_id: 9001, state: "TERMINATED", result: "SUCCESS", start_time: "2026-12-09T06:00:04Z", end_time: "2026-12-09T06:41:50Z", run_url: "https://workspace.example.org/jobs/123/runs/9001", snapshot_date: LATEST },
    { run_id: 8990, state: "TERMINATED", result: "SUCCESS", start_time: "2026-12-08T06:00:03Z", end_time: "2026-12-08T06:39:10Z", run_url: "https://workspace.example.org/jobs/123/runs/8990", snapshot_date: "2026-12-08" },
  ],
};

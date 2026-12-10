// Response shapes of contracts/api.md (the single source of truth). Every read carries `source`.

export type Tier = "lakebase" | "warehouse" | "snapshot";
export interface Source {
  tier: Tier;
  detail: string;
  as_of: string | null;
}

export type SourceSystem = "JDE_APAC" | "JDE_AMER" | "JDE_EMEA" | "ORA_INTL" | "ORA_AMER" | "SAP_S4";
export type Category = "FG" | "RM" | "WIP";
export type Holding = "CUSTOMER_CONSIGNMENT" | "INTERNAL";

// ── platform ────────────────────────────────────────────────────────────────────────────────────────────────
export interface Me {
  email: string;
  is_admin: boolean;
  admin_source: "deployer" | "bootstrap" | "granted" | null;
}

export interface MetaSource {
  source_system: string;
  source_name: string;
  platform: string;
  release: string;
  region: string;
  latest_extract_date: string | null;
  sort_order: number;
}
export interface StockStatusMeta {
  stock_status: string;
  precedence: number;
  label: string;
  fact_column: string;
}
export interface Meta {
  latest_date: string | null;
  dates: string[];
  sources: MetaSource[];
  categories: string[];
  holding_types: string[];
  stock_statuses: StockStatusMeta[];
  rule_version: number;
  source: Source;
}

export interface ResourceLink { label: string; url: string; kind: string }
export interface PlatformResources {
  groups: { title: string; links: ResourceLink[] }[];
  note: string;
}

// ── inventory reads ─────────────────────────────────────────────────────────────────────────────────────────
export interface OverviewKpis {
  on_hand_value_usd: number;
  nettable_value_usd: number;
  non_nettable_value_usd: number;
  nettable_pct: number | null;
  on_hand_qty: number;
  nettable_qty: number;
  expiring_30d_qty: number;
  customers: number;
  items: number;
  rows: number;
}
export interface MatrixCell {
  source_system: string;
  category: string;
  on_hand_qty: number;
  nettable_qty: number;
  on_hand_value_usd: number;
  nettable_value_usd: number;
  nettable_pct: number | null;
}
export interface Overview {
  date: string | null;
  kpis: OverviewKpis;
  matrix: MatrixCell[];
  by_status: { stock_status: string; label: string; qty: number; value_usd_est: number }[];
  by_holding: { holding_type: string; on_hand_value_usd: number; nettable_value_usd: number }[];
  freshness: { source_system: string; status: string; effective_extract_date: string | null }[];
  source: Source;
}

export interface TrendPoint {
  date: string;
  on_hand_qty: number;
  nettable_qty: number;
  on_hand_value_usd: number;
  nettable_value_usd: number;
  non_nettable_value_usd: number;
  carried_forward: boolean;
}
export interface Trend {
  series: TrendPoint[];
  by_source: { date: string; source_system: string; on_hand_value_usd: number; nettable_value_usd: number }[];
  source: Source;
}

/** A fact row (fact columns + item / customer attributes). */
export interface FactRow {
  snapshot_date: string;
  source_system: string;
  customer_key: string;
  item_key: string;
  inventory_category: string;
  holding_type: string;
  global_customer_id: string | null;
  global_item_id: string | null;
  uom: string | null;
  on_hand_qty: number;
  nettable_qty: number;
  non_nettable_qty: number;
  available_qty?: number;
  non_nettable_location_qty?: number;
  quality_inspection_qty?: number;
  hold_qty?: number;
  blocked_qty?: number;
  expired_qty?: number;
  restricted_qty?: number;
  returns_qty?: number;
  in_transit_qty?: number;
  wip_in_process_qty?: number;
  expiring_30d_qty: number;
  on_hand_value_usd: number;
  nettable_value_usd: number;
  non_nettable_value_usd: number;
  lot_count?: number;
  position_count?: number;
  rule_version: number;
  effective_extract_date: string | null;
  is_carried_forward: boolean;
  run_id?: string;
  _loaded_at?: string;
  customer_name?: string;
  item_number?: string;
  item_description?: string;
  franchise?: string | null;
  source_name?: string;
}
export interface SnapshotTotals {
  on_hand_qty: number;
  nettable_qty: number;
  non_nettable_qty: number;
  on_hand_value_usd: number;
  nettable_value_usd: number;
}
export interface SnapshotPage {
  date: string | null;
  total: number;
  page: number;
  page_size: number;
  totals: SnapshotTotals;
  rows: FactRow[];
  source: Source;
}
export interface Lot {
  org_code: string;
  location_code: string;
  lot_number: string;
  lot_expiry_date: string | null;
  stock_status: string;
  source_status_code: string;
  qty: number;
  value_usd: number;
}
export interface SnapshotRowDetail {
  row: FactRow | null;
  status_breakdown: { stock_status: string; label: string; qty: number; is_nettable: boolean }[];
  history: { date: string; on_hand_qty: number; nettable_qty: number }[];
  lots: Lot[];
  lots_note: string;
  source: Source;
}

export interface CustomerRow {
  customer_key: string;
  customer_name: string;
  source_system: string;
  global_customer_id: string | null;
  global_customer_name: string | null;
  country: string | null;
  customer_type: string;
  items: number;
  on_hand_qty: number;
  nettable_qty: number;
  on_hand_value_usd: number;
  nettable_value_usd: number;
  expiring_30d_qty: number;
  expired_qty: number;
}
export interface CustomerList { total: number; rows: CustomerRow[]; source: Source }
export interface CustomerDim {
  customer_key: string;
  source_system: string;
  source_customer_id?: string | null;
  customer_name: string;
  city?: string | null;
  country?: string | null;
  customer_type: string;
  global_customer_id: string | null;
  global_customer_name: string | null;
}
/** KPI block of a detail read (customers / items): same measure names as the fact. */
export interface DetailKpis {
  on_hand_qty?: number;
  nettable_qty?: number;
  non_nettable_qty?: number;
  on_hand_value_usd?: number;
  nettable_value_usd?: number;
  non_nettable_value_usd?: number;
  expiring_30d_qty?: number;
  expired_qty?: number;
  items?: number;
  customers?: number;
  [k: string]: number | undefined;
}
export interface CustomerSibling {
  customer_key: string;
  customer_name?: string;
  source_system: string;
  on_hand_qty?: number;
  nettable_qty?: number;
  on_hand_value_usd?: number;
  nettable_value_usd?: number;
}
export interface CustomerDetail {
  customer: CustomerDim | null;
  kpis: DetailKpis;
  items: FactRow[];
  siblings: CustomerSibling[];
  source: Source;
}

export interface ItemRow {
  item_key: string;
  item_number: string;
  item_description: string;
  source_system: string;
  inventory_category: string;
  franchise: string | null;
  global_item_id: string | null;
  customers: number;
  on_hand_qty: number;
  nettable_qty: number;
  on_hand_value_usd: number;
  nettable_value_usd: number;
}
export interface ItemList { total: number; rows: ItemRow[]; source: Source }
export interface ItemDim {
  item_key: string;
  source_system: string;
  source_item_id?: string;
  item_number: string;
  item_description: string;
  inventory_category: string;
  franchise: string | null;
  uom: string | null;
  is_lot_controlled?: boolean;
  global_item_id: string | null;
}
export interface ItemDetail {
  item: ItemDim | null;
  kpis: DetailKpis;
  by_customer: FactRow[];
  global: { source_system: string; item_key: string; item_number: string; on_hand_qty: number; nettable_qty: number; on_hand_value_usd: number }[];
  history: { date: string; on_hand_qty: number; nettable_qty: number }[];
  source: Source;
}

// ── data quality ────────────────────────────────────────────────────────────────────────────────────────────
export interface AuditRow {
  snapshot_date: string;
  source_system: string;
  effective_extract_date: string | null;
  status: "OK" | "CARRIED_FORWARD" | "MISSING" | string;
  bronze_rows: number | null;
  position_rows: number | null;
  fact_rows: number | null;
  on_hand_qty: number | null;
  nettable_qty: number | null;
  on_hand_value_usd: number | null;
  rule_version: number | null;
  run_id: string | null;
  loaded_at: string | null;
}
export interface DqCheck {
  snapshot_date: string;
  source_system: string;
  check_name: string;
  severity: "FAIL" | "WARN" | "INFO" | string;
  status: "PASS" | "WARN" | "FAIL" | string;
  observed_value: number | null;
  expected_value: number | null;
  detail: string | null;
  run_id: string | null;
}
export interface DqChecks {
  date: string | null;
  summary: { pass: number; warn: number; fail: number };
  rows: DqCheck[];
  source: Source;
}

// ── governed rules ──────────────────────────────────────────────────────────────────────────────────────────
export interface Rule {
  source_system: string;
  holding_type: string;
  stock_status: string;
  is_nettable: boolean;
  rationale: string;
  rule_version: number;
  updated_by: string;
  updated_at: string | null;
}
export interface Impact {
  snapshot_date: string | null;
  delta_nettable_qty: number;
  delta_nettable_value_usd: number;
  affected_rows: number;
  affected_customers: number;
  affected_items: number;
  by_category: { category: string; delta_qty: number; delta_value_usd: number }[];
}
export type RequestStatus = "PENDING" | "APPROVED" | "REJECTED" | "STALE" | "WITHDRAWN";
export interface RuleRequest {
  request_id: number;
  source_system: string;
  holding_type: string;
  stock_status: string;
  proposed_is_nettable: boolean;
  current_is_nettable: boolean;
  base_rule_version: number;
  reason: string;
  status: RequestStatus | string;
  requested_by: string;
  requested_at: string | null;
  decided_by: string | null;
  decided_at: string | null;
  decision_comment: string | null;
  impact?: Impact | null;
  impact_json?: Impact | null;
  resulting_rule_version: number | null;
}
export interface RulesResponse {
  rule_version: number;
  rules: Rule[];
  pending: RuleRequest[];
  store: "lakebase" | "unavailable";
}
export interface RuleVersion {
  rule_version: number;
  approved_by: string;
  approved_at: string | null;
  summary: string;
  request_id: number | null;
}

// ── admin ───────────────────────────────────────────────────────────────────────────────────────────────────
export interface AdminEntry {
  email: string;
  source: "deployer" | "bootstrap" | "granted";
  granted_by: string | null;
  granted_at: string | null;
  reason: string | null;
  removable: boolean;
}
export interface WorkspaceUsers {
  users: { userName: string; displayName: string }[];
  source: "scim" | "none";
  reason?: string;
}
export interface AuditEvent {
  event_id: number;
  event_ts: string;
  actor: string;
  action: string;
  target: string | null;
  detail: unknown;
}
export interface JobRun {
  run_id: number | string;
  state: string | null;
  result: string | null;
  start_time: string | number | null;
  end_time: string | number | null;
  run_url: string | null;
  snapshot_date: string | null;
}

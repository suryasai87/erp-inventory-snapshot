// Fixed vocabulary of contracts/SNAPSHOT_FACT_DESIGN.md + model/warehouse.yml. /api/meta is authoritative at
// runtime (names, order, stock statuses); these are the fallbacks while it loads and the presentation extras
// (family grouping, colours) the API does not carry.
import type { Meta, MetaSource, StockStatusMeta } from "./types";

export const SOURCE_SYSTEMS = ["JDE_APAC", "JDE_AMER", "JDE_EMEA", "ORA_INTL", "ORA_AMER", "SAP_S4"] as const;
export const CATEGORIES = ["FG", "RM", "WIP"] as const;
export const HOLDINGS = ["CUSTOMER_CONSIGNMENT", "INTERNAL"] as const;

export const CATEGORY_LABEL: Record<string, string> = { FG: "Finished goods", RM: "Raw material", WIP: "Work in process" };
export const HOLDING_LABEL: Record<string, string> = { CUSTOMER_CONSIGNMENT: "Customer consignment", INTERNAL: "Company-held (internal)" };

export interface ErpInfo { code: string; name: string; short: string; family: "JDE_E1" | "ORACLE_EBS" | "SAP_S4"; release: string; region: string }
export const ERP_INFO: Record<string, ErpInfo> = {
  JDE_APAC: { code: "JDE_APAC", name: "JD Edwards APAC", short: "JDE APAC", family: "JDE_E1", release: "9.2", region: "APAC" },
  JDE_AMER: { code: "JDE_AMER", name: "JD Edwards Americas 9.0", short: "JDE AMER", family: "JDE_E1", release: "9.0", region: "Americas" },
  JDE_EMEA: { code: "JDE_EMEA", name: "JD Edwards EMEA 9.1", short: "JDE EMEA", family: "JDE_E1", release: "9.1", region: "EMEA" },
  ORA_INTL: { code: "ORA_INTL", name: "Oracle International", short: "Oracle INTL", family: "ORACLE_EBS", release: "R12.2", region: "EMEA" },
  ORA_AMER: { code: "ORA_AMER", name: "Oracle Americas", short: "Oracle Americas", family: "ORACLE_EBS", release: "R12.2", region: "Americas" },
  SAP_S4: { code: "SAP_S4", name: "SAP S/4HANA", short: "SAP S4", family: "SAP_S4", release: "2023", region: "Global" },
};

export const FAMILY_LABEL: Record<string, string> = { JDE_E1: "JD Edwards E1", ORACLE_EBS: "Oracle EBS", SAP_S4: "SAP S/4HANA", ALL: "All ERPs" };
/** One accent per platform family (token-based so light/dark both work). */
export const FAMILY_COLOR: Record<string, string> = {
  JDE_E1: "hsl(var(--db-orange))",
  ORACLE_EBS: "hsl(var(--db-lava))",
  SAP_S4: "hsl(var(--info))",
  ALL: "hsl(var(--muted-foreground))",
};

/** Precedence order (1 wins) — model/warehouse.yml stock_statuses. */
export const STOCK_STATUSES: StockStatusMeta[] = [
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

/** How each platform produces a status (SNAPSHOT_FACT_DESIGN.md §3) — shown next to the precedence table. */
export const STATUS_SOURCE_CODES: Record<string, { jde: string; oracle: string; sap: string }> = {
  EXPIRED: { jde: "lot IOMMEJ (Julian) < snapshot", oracle: "lot expiration_date < snapshot", sap: "MCH1.VFDAT < snapshot" },
  BLOCKED: { jde: "lot status R (rejected), M (MRB)", oracle: "material status Quarantine", sap: "SPEME / CSPEM" },
  HOLD: { jde: "lot status H", oracle: "material status QA Hold", sap: "—" },
  QUALITY_INSPECTION: { jde: "lot status Q, I", oracle: "material status Inspection", sap: "INSME / CINSM / KUINS" },
  RESTRICTED: { jde: "—", oracle: "—", sap: "EINME / CEINM / KUEIN" },
  RETURNS: { jde: "—", oracle: "—", sap: "RETME / CRETM" },
  IN_TRANSIT: { jde: "—", oracle: "—", sap: "UMLME / CUMLM" },
  NON_NETTABLE_LOCATION: { jde: "—", oracle: "subinventory availability_type = 2", sap: "MARD.DISKZ = '2'" },
  AVAILABLE: { jde: "lot status blank", oracle: "Active, nettable subinventory", sap: "LABST / CLABS / KULAB" },
  WIP_IN_PROCESS: { jde: "open F4801 work orders", oracle: "open WIP_DISCRETE_JOBS", sap: "open AFPO of released AUFK" },
};

/** Stock statuses in precedence order (meta first, fallback otherwise). */
export function statusesOf(meta: Meta | null | undefined): StockStatusMeta[] {
  const s = meta?.stock_statuses?.length ? meta.stock_statuses : STOCK_STATUSES;
  return [...s].sort((a, b) => a.precedence - b.precedence);
}

/** ERP sources in display order (meta first, fallback otherwise). */
export function sourcesOf(meta: Meta | null | undefined): MetaSource[] {
  if (meta?.sources?.length) return [...meta.sources].sort((a, b) => a.sort_order - b.sort_order);
  return SOURCE_SYSTEMS.map((code, i) => ({
    source_system: code, source_name: ERP_INFO[code].name, platform: ERP_INFO[code].family, release: ERP_INFO[code].release,
    region: ERP_INFO[code].region, latest_extract_date: null, sort_order: i + 1,
  }));
}

export function erpName(code: string | null | undefined, meta?: Meta | null): string {
  if (!code) return "—";
  return meta?.sources?.find((s) => s.source_system === code)?.source_name ?? ERP_INFO[code]?.name ?? code;
}

export function erpShort(code: string | null | undefined): string {
  if (!code) return "—";
  return ERP_INFO[code]?.short ?? code;
}

export function familyOfErp(code: string, meta?: Meta | null): string {
  const p = meta?.sources?.find((s) => s.source_system === code)?.platform;
  return p ?? ERP_INFO[code]?.family ?? "ALL";
}

export function statusLabel(code: string, meta?: Meta | null): string {
  return statusesOf(meta).find((s) => s.stock_status === code)?.label ?? code.replace(/_/g, " ").toLowerCase();
}

/** Customer key "<SRC>|<id>" → the id part (INTERNAL / UNRESOLVED stay readable). */
export function keyTail(key: string | null | undefined): string {
  if (!key) return "—";
  const i = key.indexOf("|");
  return i >= 0 ? key.slice(i + 1) : key;
}

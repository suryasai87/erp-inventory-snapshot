// Presentation defaults shared by every adapter: Databricks products (badges + legend) and the medallion swimlanes.
// An adapter may pass its own lanes; these cover the usual lakehouse layout (bronze → silver → gold → ML + Lakebase).
import type { ErLane, ErProduct } from "./types";

export const PRODUCTS: Record<string, ErProduct> = {
  "unity-catalog": { key: "unity-catalog", label: "Unity Catalog", role: "Governed tables, comments, permissions and lineage for every analytical layer" },
  "delta-lake": { key: "delta-lake", label: "Delta Lake", role: "Open table format of the medallion layers" },
  lakebase: { key: "lakebase", label: "Lakebase", role: "Managed Postgres for the app's transactional state and audit trail" },
  lakeflow: { key: "lakeflow", label: "Lakeflow Jobs", role: "Serverless daily job: land → rules sync → conform → snapshot → DQ → serve" },
  "databricks-apps": { key: "databricks-apps", label: "Databricks Apps", role: "The app itself: reads the served snapshot, writes only governed rules, admins and audit" },
  databricks: { key: "databricks", label: "Databricks", role: "The platform boundary" },
};

/** Products the legend explains, in order. */
export const LEGEND_PRODUCTS = ["unity-catalog", "delta-lake", "lakebase", "databricks-apps"];

export const MEDALLION_LANES: ErLane[] = [
  { id: "bronze", title: "Bronze", tag: "ERP extracts", hue: 22, sat: 78, products: ["unity-catalog", "delta-lake"],
    meaning: "Daily ERP extracts stored exactly as each ERP stores them (padding, Julian dates, implied decimals)", storage: "Unity Catalog Delta tables" },
  { id: "silver", title: "Silver", tag: "conformed", hue: 214, sat: 22, products: ["unity-catalog", "delta-lake"],
    meaning: "Atomic conformed positions: org × location × item × lot × stock status × customer", storage: "Unity Catalog Delta tables" },
  { id: "gold", title: "Gold", tag: "snapshot fact", hue: 40, sat: 88, products: ["unity-catalog", "delta-lake"],
    meaning: "The daily periodic snapshot fact, its rollup, dimensions, governed reference maps and DQ", storage: "Unity Catalog Delta tables + metric view" },
  { id: "serving", title: "Lakebase serving", tag: "synced", hue: 183, sat: 70, products: ["lakebase"],
    meaning: "Gold served to the app at OLTP latency (read-only synced tables)", storage: "Lakebase synced tables" },
  { id: "lakebase", title: "Lakebase app", tag: "governed", hue: 262, sat: 60, products: ["lakebase", "databricks-apps"],
    meaning: "Governed nettable rules, change requests, app admins and the audit trail", storage: "Lakebase Postgres (app schema)" },
];

/** A lane for a layer the defaults do not know (kept neutral so it never looks like a status colour). */
export function fallbackLane(id: string): ErLane {
  return { id, title: id.charAt(0).toUpperCase() + id.slice(1), tag: "layer", hue: 220, sat: 10, products: ["unity-catalog"],
    meaning: "", storage: "" };
}

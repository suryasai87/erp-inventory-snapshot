import type { ReactNode } from "react";
import { AppWindow, Boxes, Database, FileStack, GitPullRequestArrow, Layers, RefreshCcw, Scale, Server, Sparkles } from "lucide-react";
import type { FlowEdge, FlowGroup, FlowLane, FlowNode } from "../../components";

// The How It Works diagram: six ERP instances (three platform families) → bronze → silver → gold snapshot fact →
// Lakebase serving → this app, plus the governance loop that feeds approved nettable rules back into the snapshot.

const C = {
  jde: "hsl(var(--db-orange))",
  oracle: "hsl(var(--db-lava))",
  sap: "hsl(var(--info))",
  bronze: "hsl(22 78% 56%)",
  silver: "hsl(214 20% 66%)",
  gold: "hsl(40 92% 56%)",
  lakebase: "hsl(var(--db-teal))",
  app: "hsl(var(--primary))",
  gov: "hsl(var(--violet))",
};
const IC = { size: 14 };

function Chips({ items, color }: { items: string[]; color: string }) {
  return (
    <div className="mt-1 flex flex-wrap gap-1">
      {items.map((t) => (
        <span key={t} className="rounded px-1.5 py-px font-mono text-[9.5px] leading-tight"
          style={{ background: `color-mix(in srgb, ${color} 14%, transparent)`, color: "hsl(var(--foreground))", border: `1px solid color-mix(in srgb, ${color} 30%, transparent)` }}>{t}</span>
      ))}
    </div>
  );
}

const ERP_W = 188;
const ERP_H = 62;
const MAIN_Y = 140;
const MAIN_H = 222;
const MAIN_W = 176;

export const FLOW_WIDTH = 1300;
export const FLOW_HEIGHT = 568;

export const LANES: FlowLane[] = [
  { x: 6, w: 218, label: "ERP sources", hint: "systems of record · read-only", color: "hsl(var(--muted-foreground))" },
  { x: 236, w: 204, label: "Bronze", hint: "as the ERP stores it", color: C.bronze },
  { x: 450, w: 204, label: "Silver", hint: "conform + decode", color: C.silver },
  { x: 664, w: 204, label: "Gold", hint: "daily snapshot fact", color: C.gold },
  { x: 878, w: 204, label: "Lakebase", hint: "serving + governed rules", color: C.lakebase },
  { x: 1092, w: 202, label: "This app", hint: "Databricks Apps", color: C.app },
];

export const GROUPS: FlowGroup[] = [
  { x: 14, y: 52, w: 204, h: 214, label: "JD Edwards E1", color: C.jde },
  { x: 14, y: 276, w: 204, h: 148, label: "Oracle EBS", color: C.oracle },
  { x: 14, y: 434, w: 204, h: 84, label: "SAP S/4HANA", color: C.sap },
  { x: 664, y: 404, w: 630, h: 156, label: "Governance loop", color: C.gov, labelCenter: true },
];

const erp = (id: string, y: number, title: string, subtitle: string, accent: string): FlowNode => ({
  id, x: 22, y, w: ERP_W, h: ERP_H, title, subtitle, accent, icon: <Server {...IC} />,
});

export const NODES: FlowNode[] = [
  erp("JDE_APAC", 64, "JDE APAC", "JDE E1 9.2 · AU JP SG CN", C.jde),
  erp("JDE_AMER", 130, "JD Edwards Americas 9.0", "JDE E1 9.0 · Americas", C.jde),
  erp("JDE_EMEA", 196, "JD Edwards EMEA 9.1", "JDE E1 9.1 · EMEA · 2 implied dp", C.jde),
  erp("ORA_INTL", 288, "Oracle INTL", "EBS R12.2 · IE DE CH UK", C.oracle),
  erp("ORA_AMER", 354, "Oracle Americas", "EBS R12.2 · US CA", C.oracle),
  erp("SAP_S4", 446, "SAP S4", "S/4HANA 2023 · 4 plants", C.sap),
  {
    id: "bronze", x: 250, y: MAIN_Y, w: MAIN_W, h: MAIN_H, step: 2, title: "Bronze landing", subtitle: "erp_inv_bronze · one table per ERP object",
    icon: <FileStack {...IC} />, accent: C.bronze,
    body: <Chips color={C.bronze} items={["F41021 · F4108", "MTL_ONHAND…", "MARD · MCHB · MSKU", "extract_manifest", "_extract_date"]} />,
  },
  {
    id: "silver", x: 464, y: MAIN_Y, w: MAIN_W, h: MAIN_H, step: 3, title: "Silver conform", subtitle: "inv_position_daily · one row per quantity slice",
    icon: <Layers {...IC} />, accent: C.silver,
    body: <Chips color={C.silver} items={["Julian CYYDDD", "implied decimals", "MCU padding", "batch double count", "leading zeros", "price unit", "lot > subinv status", "vendor-owned out"]} />,
  },
  {
    id: "gold", x: 678, y: MAIN_Y, w: MAIN_W, h: MAIN_H, step: 4, title: "Gold snapshot fact", subtitle: "fact_inventory_snapshot_daily · periodic snapshot",
    icon: <Boxes {...IC} />, accent: C.gold,
    body: (
      <div className="mt-1 space-y-1" data-testid="grain-chip">
        <div className="rounded-md px-1.5 py-1 font-mono text-[9.5px] font-semibold leading-snug" style={{ background: `color-mix(in srgb, ${C.gold} 18%, transparent)`, border: `1px solid color-mix(in srgb, ${C.gold} 45%, transparent)` }}>
          grain: date × ERP × customer × item × category
        </div>
        <Chips color={C.gold} items={["on hand", "nettable", "non-nettable", "10 stock statuses", "rule_version"]} />
      </div>
    ),
  },
  {
    id: "serving", x: 892, y: MAIN_Y, w: MAIN_W, h: MAIN_H, step: 5, title: "Lakebase serving", subtitle: "erp_inv_serving · synced tables (read-only, PK)",
    icon: <Database {...IC} />, accent: C.lakebase,
    body: <Chips color={C.lakebase} items={["fact", "agg_inventory_daily", "inv_position_latest", "dims · DQ · refs"]} />,
  },
  {
    id: "app", x: 1104, y: MAIN_Y, w: 180, h: MAIN_H, step: 6, title: "This app", subtitle: "one read choke point — reads never fail",
    icon: <AppWindow {...IC} />, accent: C.app,
    body: (
      <ol className="mt-1 space-y-0.5 text-[10px] leading-snug">
        <li><span className="font-mono font-bold text-success">1</span> Lakebase serving</li>
        <li><span className="font-mono font-bold text-info">2</span> warehouse (UC gold)</li>
        <li><span className="font-mono font-bold text-warning">3</span> shipped snapshot</li>
      </ol>
    ),
  },
  {
    id: "propose", x: 1104, y: 428, w: 180, h: 112, step: 7, title: "Propose → approve", subtitle: "reason ≥ 10 chars · exact impact preview · admin decides",
    icon: <GitPullRequestArrow {...IC} />, accent: C.gov,
  },
  {
    id: "rules", x: 892, y: 428, w: MAIN_W, h: 112, step: 8, title: "Nettable rules", subtitle: "Lakebase erpinv_app · versioned + audited",
    icon: <Scale {...IC} />, accent: C.gov,
  },
  {
    id: "rules_sync", x: 678, y: 428, w: MAIN_W, h: 112, step: 9, title: "rules_sync", subtitle: "daily step 2 → UC ref_nettable_rule (history kept)",
    icon: <RefreshCcw {...IC} />, accent: C.gov,
  },
];

const ERP_IDS = ["JDE_APAC", "JDE_AMER", "JDE_EMEA", "ORA_INTL", "ORA_AMER", "SAP_S4"];
const ERP_COLOR = [C.jde, C.jde, C.jde, C.oracle, C.oracle, C.sap];

export const EDGES: FlowEdge[] = [
  ...ERP_IDS.map((id, i): FlowEdge => ({ from: id, to: "bronze", toAt: 0.12 + i * 0.152, color: ERP_COLOR[i], dots: 2 })),
  { from: "bronze", to: "silver", color: C.bronze, dots: 3 },
  { from: "silver", to: "gold", color: C.silver, dots: 3 },
  { from: "gold", to: "serving", color: C.gold, dots: 3 },
  { from: "serving", to: "app", color: C.lakebase, dots: 3 },
  { from: "app", to: "propose", fromSide: "bottom", toSide: "top", color: C.gov, dots: 2, label: "business owner" },
  { from: "propose", to: "rules", fromSide: "left", toSide: "right", color: C.gov, dots: 2 },
  { from: "rules", to: "rules_sync", fromSide: "left", toSide: "right", color: C.gov, dots: 2 },
  { from: "rules_sync", to: "gold", fromSide: "top", toSide: "bottom", color: C.gov, dots: 3, label: "rule version in force" },
];

export const STEPS: { n: string; title: string; text: string; icon: ReactNode }[] = [
  { n: "1", title: "Six ERPs, three platforms", icon: <Server size={15} />,
    text: "JDE APAC and JD Edwards Americas 9.0 / JD Edwards EMEA 9.1 share the JD Edwards E1 adapter, Oracle INTL and Oracle Americas the Oracle EBS one, SAP S4 its own. Per-instance differences live in ref_source_system, never in code." },
  { n: "2", title: "Bronze keeps the ERP's encoding", icon: <FileStack size={15} />,
    text: "Every daily extract lands as the ERP stores it and is recorded in extract_manifest. A missing extract is carried forward up to 3 days (flagged), then MISSING." },
  { n: "3", title: "Silver decodes the traps", icon: <Layers size={15} />,
    text: "Julian dates, implied decimals, right-justified branch codes, SAP batch double count, leading zeros, price units, lot-over-subinventory status, vendor-owned stock excluded — each proven by a test." },
  { n: "4", title: "Gold: one periodic snapshot", icon: <Boxes size={15} />,
    text: "Silver rolls up to date × ERP × customer × item × category with the rule version in force. Re-running a date replaces exactly that date; history is never re-stated." },
  { n: "5–6", title: "Served from Lakebase", icon: <Sparkles size={15} />,
    text: "Lakebase synced tables serve the app in milliseconds. If Lakebase is down the app reads the warehouse, then its shipped snapshot — and the source pill says so." },
  { n: "7–9", title: "Governed nettable rules", icon: <Scale size={15} />,
    text: "Business owners propose a rule change with a reason, see its exact impact, and an admin approves. rules_sync carries the new version into the next snapshot." },
];

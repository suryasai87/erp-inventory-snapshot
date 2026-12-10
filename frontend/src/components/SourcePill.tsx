import { Database, FileArchive, Layers, ShieldCheck, ShieldOff } from "lucide-react";
import { ReactNode } from "react";
import { date } from "../lib/format";
import type { Source, Tier } from "../lib/types";
import { Tooltip } from "./Tooltip";

const MAP: Record<Tier, { label: string; cls: string; icon: ReactNode; explain: string }> = {
  lakebase: { label: "Lakebase · serving", cls: "bg-success/10 border-success/35 text-success", icon: <Database size={13} />,
    explain: "Served from the Lakebase synced tables (gold → Postgres schema erp_inv_serving) in milliseconds." },
  warehouse: { label: "Warehouse · Unity Catalog", cls: "bg-info/10 border-info/35 text-info", icon: <Layers size={13} />,
    explain: "Lakebase did not answer, so this read went to the gold tables in Unity Catalog through the SQL warehouse." },
  snapshot: { label: "Snapshot", cls: "bg-warning/10 border-warning/45 text-warning", icon: <FileArchive size={13} />,
    explain: "Lakebase and the warehouse were both unavailable, so the app is showing the snapshot of the gold tables shipped with it (latest date + 90-day aggregates)." },
};

/** Which tier served the page: green Lakebase, blue warehouse, amber Snapshot (degraded) — with the detail on hover. */
export function SourcePill({ source }: { source: Source | null | undefined }) {
  if (!source || !MAP[source.tier]) return null;
  const m = MAP[source.tier];
  return (
    <Tooltip side="bottom" width={340} content={
      <span className="block space-y-1.5">
        <span className="block font-semibold">{m.label}</span>
        <span className="block text-muted-foreground">{m.explain}</span>
        {source.detail && <span className={`block ${source.tier === "snapshot" ? "text-warning" : "text-foreground"}`} data-testid="source-detail">{source.detail}</span>}
        {source.as_of && <span className="block font-mono">data as of {date(source.as_of)}</span>}
      </span>
    }>
      <span tabIndex={0} data-testid="source-pill" data-tier={source.tier} data-tone={source.tier === "snapshot" ? "amber" : source.tier === "warehouse" ? "blue" : "green"}
        aria-label={`Data source: ${m.label}${source.detail ? `. ${source.detail}` : ""}`}
        className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-ui-xs font-semibold ${m.cls}`}>
        {m.icon}
        {m.label}
        {source.as_of && <span className="font-mono font-normal opacity-80">· {source.as_of}</span>}
      </span>
    </Tooltip>
  );
}

/** For pages whose data lives in the app's governed Lakebase store (rules, admins) rather than the read tiers. */
export function StorePill({ available, label, detail }: { available: boolean; label?: string; detail?: string }) {
  const text = label ?? (available ? "Lakebase · erpinv_app" : "Read-only · Unity Catalog");
  return (
    <Tooltip side="bottom" width={320} content={<span className="block space-y-1.5"><span className="block font-semibold">{text}</span>
      <span className="block text-muted-foreground">{detail ?? (available
        ? "Governed app store in Lakebase: every change is versioned and audited."
        : "The governed Lakebase store is unavailable — showing the latest approved rules from Unity Catalog, read-only.")}</span></span>}>
      <span tabIndex={0} data-testid="store-pill" data-available={String(available)}
        className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-ui-xs font-semibold ${available ? "border-success/35 bg-success/10 text-success" : "border-warning/45 bg-warning/10 text-warning"}`}>
        {available ? <ShieldCheck size={13} /> : <ShieldOff size={13} />}
        {text}
      </span>
    </Tooltip>
  );
}

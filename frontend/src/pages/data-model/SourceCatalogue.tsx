import { ChevronDown, Server } from "lucide-react";
import { useState } from "react";
import { Card } from "../../components";
import { FAMILY_COLOR, FAMILY_LABEL } from "../../lib/erp";
import { ERP_FAMILIES, familyOf } from "../../modules/datamodel";

interface RawTable { name: string; layer?: string; schema?: string; desc?: string; columns?: { name: string; type: string; desc?: string }[] }

/** Bronze source-table catalogue grouped by ERP platform family (from /api/data-model tables with layer bronze). */
export function SourceCatalogue({ tables }: { tables: RawTable[] }) {
  const bronze = tables.filter((t) => (t.layer ?? "").toLowerCase() === "bronze" || (t.schema ?? "").toLowerCase().includes("bronze"));
  const groups = [...ERP_FAMILIES.map((f) => ({ id: f.id as string, label: f.label as string, note: f.note as string })), { id: "ALL", label: "Shared", note: "Landing control for every ERP" }]
    .map((g) => ({ ...g, tables: bronze.filter((t) => familyOf(t) === g.id) }))
    .filter((g) => g.tables.length > 0);
  if (!groups.length) return null;
  return (
    <Card title="Bronze source tables by ERP family" subtitle="Every landed ERP object, stored the way the ERP stores it (padding, leading zeros, implied decimals, Julian dates) — decoding is silver's job." testId="source-catalogue">
      <div className="grid gap-4 xl:grid-cols-3">
        {groups.map((g) => (
          <section key={g.id} data-testid={`family-${g.id}`} className="min-w-0">
            <h3 className="mb-1 flex items-center gap-2 text-ui-sm font-bold">
              <Server size={14} style={{ color: FAMILY_COLOR[g.id] ?? FAMILY_COLOR.ALL }} />{FAMILY_LABEL[g.id] ?? g.label}
              <span className="font-mono text-ui-2xs font-normal text-muted-foreground">{g.tables.length} tables</span>
            </h3>
            <p className="mb-2 text-ui-2xs text-muted-foreground">{g.note}</p>
            <ul className="space-y-1">{g.tables.map((t) => <TableRow key={t.name} t={t} />)}</ul>
          </section>
        ))}
      </div>
    </Card>
  );
}

function TableRow({ t }: { t: RawTable }) {
  const [open, setOpen] = useState(false);
  const cols = t.columns ?? [];
  return (
    <li className="rounded-lg border border-border/70 bg-background/30" data-testid="source-table">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex w-full items-start justify-between gap-2 px-2.5 py-1.5 text-left">
        <span className="min-w-0">
          <span className="block font-mono text-ui-xs font-semibold">{t.name}</span>
          {t.desc && <span className="block truncate text-ui-2xs text-muted-foreground" title={t.desc}>{t.desc}</span>}
        </span>
        <span className="flex shrink-0 items-center gap-1 font-mono text-ui-2xs text-muted-foreground">{cols.length} cols <ChevronDown size={12} className={`transition ${open ? "rotate-180" : ""}`} /></span>
      </button>
      {open && cols.length > 0 && (
        <table className="w-full border-t border-border/60 text-ui-2xs" aria-label={`Columns of ${t.name}`}>
          <tbody>
            {cols.map((c) => (
              <tr key={c.name} className="border-b border-border/40 last:border-0">
                <td className="px-2.5 py-1 font-mono font-medium">{c.name}</td>
                <td className="px-2 py-1 font-mono text-muted-foreground">{c.type}</td>
                <td className="px-2.5 py-1 text-muted-foreground">{c.desc}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </li>
  );
}

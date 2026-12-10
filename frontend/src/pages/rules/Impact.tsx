import type { ReactNode } from "react";
import { CATEGORY_LABEL } from "../../lib/erp";
import { date, num, qtyDelta, usdDelta } from "../../lib/format";
import type { Impact, RuleRequest } from "../../lib/types";

/** The impact of a request: from the request itself (`impact`, or `impact_json` as stored). */
export const impactOf = (r: RuleRequest | null | undefined): Impact | null => (r ? r.impact ?? r.impact_json ?? null : null);

/** Exact impact preview of a rule change on the latest snapshot (computed by the server from inv_position_latest). */
export function ImpactView({ impact, compact = false }: { impact: Impact | null; compact?: boolean }) {
  if (!impact) return <p className="text-ui-xs text-muted-foreground" data-testid="impact-none">No impact preview recorded for this request.</p>;
  const up = impact.delta_nettable_value_usd > 0;
  const zero = Math.abs(impact.delta_nettable_value_usd) < 0.005 && Math.abs(impact.delta_nettable_qty) < 1e-9;
  const tone = zero ? "text-muted-foreground" : up ? "text-success" : "text-destructive";
  return (
    <div data-testid="impact" className="space-y-2">
      <div className={`grid gap-2 ${compact ? "grid-cols-2 sm:grid-cols-4" : "grid-cols-2 sm:grid-cols-5"}`}>
        <Stat label="Δ nettable value" value={<span className={tone} data-testid="impact-delta-value">{usdDelta(impact.delta_nettable_value_usd)}</span>} />
        <Stat label="Δ nettable qty" value={<span className={tone}>{qtyDelta(impact.delta_nettable_qty)}</span>} />
        <Stat label="Customers" value={num(impact.affected_customers)} />
        <Stat label="Items" value={num(impact.affected_items)} />
        {!compact && <Stat label="Fact rows" value={num(impact.affected_rows)} />}
      </div>
      {!compact && impact.by_category.length > 0 && (
        <table className="w-full text-ui-xs" aria-label="Impact by category" data-testid="impact-by-category">
          <thead><tr className="text-left text-ui-2xs uppercase tracking-wide text-muted-foreground"><th className="py-1">Category</th><th className="py-1 text-right">Δ qty</th><th className="py-1 text-right">Δ value</th></tr></thead>
          <tbody>
            {impact.by_category.map((c) => (
              <tr key={c.category} className="border-t border-border/50">
                <td className="py-1"><span className="font-mono">{c.category}</span> <span className="text-muted-foreground">{CATEGORY_LABEL[c.category] ?? ""}</span></td>
                <td className="num py-1 text-right">{qtyDelta(c.delta_qty)}</td>
                <td className="num py-1 text-right">{usdDelta(c.delta_value_usd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="text-ui-2xs text-muted-foreground">Measured on the {impact.snapshot_date ? `${date(impact.snapshot_date)} ` : ""}latest positions. Past snapshots are never re-stated.</p>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="rounded-lg border border-border/80 bg-background/40 px-2.5 py-1.5">
      <div className="text-ui-2xs font-semibold uppercase tracking-wide text-muted-foreground">{label}</div>
      <div className="num text-ui-md font-medium">{value}</div>
    </div>
  );
}

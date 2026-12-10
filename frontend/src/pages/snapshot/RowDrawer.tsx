import { Check, X } from "lucide-react";
import { EmptyState, ErpBadge, ErrorState, MultiSparkline, SideDrawer, SkeletonCard, SourcePill, StatusChip } from "../../components";
import { useAppState } from "../../context/AppState";
import { useApi } from "../../hooks/useApi";
import { withQuery } from "../../lib/api";
import { CATEGORY_LABEL, HOLDING_LABEL, keyTail, statusesOf } from "../../lib/erp";
import { date, daysBetween, qty, shortDate, usd } from "../../lib/format";
import type { FactRow, SnapshotRowDetail } from "../../lib/types";

export interface RowKey {
  source_system: string;
  customer_key: string;
  item_key: string;
  category: string;
  /** Row's snapshot date (the drawer reads exactly that date). */
  date?: string | null;
  /** Shown while the detail loads. */
  preview?: Partial<FactRow>;
}

/** Expiry chip for a lot relative to the snapshot date: expired (red), ≤ 30 days (amber), later (neutral). */
export function ExpiryChip({ expiry, asOf }: { expiry: string | null; asOf: string | null }) {
  if (!expiry) return <span className="text-ui-2xs text-muted-foreground">no expiry</span>;
  const d = asOf ? daysBetween(asOf, expiry) : null;
  if (d !== null && d < 0) return <StatusChip status="EXPIRED" tone="danger" label={`expired ${shortDate(expiry)}`} title={`Expired ${-d} days before the snapshot`} />;
  if (d !== null && d <= 30) return <StatusChip status="EXPIRING" tone="warning" label={`${d} d · ${shortDate(expiry)}`} title="Expires within 30 days of the snapshot" />;
  return <StatusChip status="OK" tone="neutral" label={date(expiry)} />;
}

/** Side drawer for one fact row: status breakdown with nettable flags, 90-day history, lots (latest date only). */
export function RowDrawer({ target, onClose }: { target: RowKey | null; onClose: () => void }) {
  const { meta } = useAppState();
  const path = target ? withQuery("/snapshot/row", { date: target.date ?? undefined, source_system: target.source_system, customer_key: target.customer_key, item_key: target.item_key, category: target.category }) : null;
  const q = useApi<SnapshotRowDetail>(path);
  const d = q.data;
  const row = d?.row ?? null;
  const pv = target?.preview;
  const uom = row?.uom ?? pv?.uom ?? null;
  const statuses = statusesOf(meta);
  const breakdown = [...(d?.status_breakdown ?? [])].sort((a, b) =>
    (statuses.find((s) => s.stock_status === a.stock_status)?.precedence ?? 99) - (statuses.find((s) => s.stock_status === b.stock_status)?.precedence ?? 99));
  const total = breakdown.reduce((s, b) => s + Math.max(0, b.qty), 0) || 1;
  const asOf = row?.snapshot_date ?? target?.date ?? null;

  return (
    <SideDrawer open={!!target} onClose={onClose} testId="row-drawer" width={760}
      title={<span><span className="font-mono">{row?.item_number ?? pv?.item_number ?? target?.item_key}</span> · {row?.item_description ?? pv?.item_description ?? ""}</span>}
      subtitle={target && (
        <span className="flex flex-wrap items-center gap-2">
          <ErpBadge code={target.source_system} meta={meta} full />
          <span>{row?.customer_name ?? pv?.customer_name ?? keyTail(target.customer_key)}</span>
          <span>· {CATEGORY_LABEL[target.category] ?? target.category}</span>
          {(row?.holding_type ?? pv?.holding_type) && <span>· {HOLDING_LABEL[(row?.holding_type ?? pv?.holding_type)!] ?? row?.holding_type}</span>}
          {asOf && <span className="font-mono">· {asOf}</span>}
        </span>
      )}
      actions={<SourcePill source={q.source} />}>
      {q.error && !d ? <ErrorState compact title="This row could not load" error={q.error} onRetry={q.reload} />
        : !d ? <SkeletonCard lines={8} />
        : !row ? <EmptyState compact title="No fact row for this key on this date" message={d.source?.detail || "The row may not exist on the selected snapshot date."} />
        : (
          <>
            <section className="grid grid-cols-2 gap-2 sm:grid-cols-4" data-testid="row-kpis">
              {([
                ["On hand", qty(row.on_hand_qty, uom), usd(row.on_hand_value_usd)],
                ["Nettable", qty(row.nettable_qty, uom), usd(row.nettable_value_usd)],
                ["Non-nettable", qty(row.non_nettable_qty, uom), usd(row.non_nettable_value_usd)],
                ["Expiring ≤ 30 d", qty(row.expiring_30d_qty, uom), `${row.lot_count ?? 0} lots`],
              ] as const).map(([l, a, b]) => (
                <div key={l} className="rounded-lg border border-border/80 bg-background/40 px-3 py-2">
                  <div className="text-ui-2xs font-semibold uppercase tracking-wide text-muted-foreground">{l}</div>
                  <div className="num text-ui-lg font-medium">{a}</div>
                  <div className="num text-ui-2xs text-muted-foreground">{b}</div>
                </div>
              ))}
            </section>
            <div className="flex flex-wrap gap-2 text-ui-2xs text-muted-foreground">
              <span className="rounded border border-border px-1.5 py-px font-mono">rule version {row.rule_version}</span>
              <span className="rounded border border-border px-1.5 py-px font-mono">extract {row.effective_extract_date ?? "—"}</span>
              {row.is_carried_forward && <StatusChip status="CARRIED_FORWARD" label="carried forward" />}
              {row.global_item_id && <span className="rounded border border-border px-1.5 py-px font-mono">{row.global_item_id}</span>}
              {row.global_customer_id && <span className="rounded border border-border px-1.5 py-px font-mono">{row.global_customer_id}</span>}
            </div>

            <section data-testid="status-breakdown">
              <h3 className="mb-2 text-ui-sm font-bold">Stock status breakdown</h3>
              {breakdown.length ? (
                <>
                  <div className="mb-2 flex h-3 overflow-hidden rounded-full bg-muted" aria-hidden>
                    {breakdown.filter((b) => b.qty > 0).map((b) => (
                      <span key={b.stock_status} style={{ width: `${(b.qty / total) * 100}%`, background: b.is_nettable ? "hsl(var(--success))" : b.stock_status === "WIP_IN_PROCESS" ? "hsl(var(--violet))" : "hsl(var(--warning))" }} />
                    ))}
                  </div>
                  <table className="w-full text-ui-xs" aria-label="Stock status breakdown">
                    <thead><tr className="text-left text-ui-2xs uppercase tracking-wide text-muted-foreground"><th className="py-1">Status</th><th className="py-1 text-right">Quantity</th><th className="py-1 text-right">Nettable</th></tr></thead>
                    <tbody>
                      {breakdown.map((b) => (
                        <tr key={b.stock_status} className="border-t border-border/50" data-testid="breakdown-row">
                          <td className="py-1.5"><span className="font-medium">{b.label}</span> <span className="font-mono text-ui-2xs text-muted-foreground">{b.stock_status}</span></td>
                          <td className="num py-1.5 text-right">{qty(b.qty, uom)}</td>
                          <td className="py-1.5 text-right">
                            {b.is_nettable
                              ? <span className="inline-flex items-center gap-1 text-success" aria-label="nettable"><Check size={13} /> nettable</span>
                              : <span className="inline-flex items-center gap-1 text-muted-foreground" aria-label="not nettable"><X size={13} /> not nettable</span>}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              ) : <EmptyState compact title="No status breakdown" />}
            </section>

            <section data-testid="row-history">
              <h3 className="mb-2 text-ui-sm font-bold">90 days · on hand vs nettable <span className="font-normal text-muted-foreground">({uom ?? "primary UOM"})</span></h3>
              <MultiSparkline label="On hand and nettable quantity over 90 days" series={[
                { key: "on", label: "On hand", color: "hsl(var(--primary))", values: d.history.map((h) => h.on_hand_qty) },
                { key: "net", label: "Nettable", color: "hsl(var(--success))", values: d.history.map((h) => h.nettable_qty) },
              ]} />
              {d.history.length > 1 && <div className="mt-1 flex justify-between font-mono text-ui-2xs text-muted-foreground"><span>{shortDate(d.history[0].date)}</span><span>{shortDate(d.history[d.history.length - 1].date)}</span></div>}
            </section>

            <section data-testid="row-lots">
              <h3 className="mb-2 text-ui-sm font-bold">Lots</h3>
              {d.lots.length ? (
                <div className="overflow-x-auto rounded-lg border border-border/80">
                  <table className="w-full text-ui-xs" aria-label="Lots">
                    <thead className="bg-card/90"><tr className="text-left text-ui-2xs uppercase tracking-wide text-muted-foreground">
                      <th className="px-2 py-1.5">Org · location</th><th className="px-2 py-1.5">Lot</th><th className="px-2 py-1.5">Expiry</th><th className="px-2 py-1.5">Status</th><th className="px-2 py-1.5 text-right">Qty</th><th className="px-2 py-1.5 text-right">Value</th>
                    </tr></thead>
                    <tbody>
                      {d.lots.map((l, i) => (
                        <tr key={`${l.org_code}-${l.location_code}-${l.lot_number}-${l.stock_status}-${i}`} className="border-t border-border/50" data-testid="lot-row">
                          <td className="px-2 py-1.5 font-mono">{l.org_code} · {l.location_code}</td>
                          <td className="px-2 py-1.5 font-mono">{l.lot_number || "—"}</td>
                          <td className="px-2 py-1.5"><ExpiryChip expiry={l.lot_expiry_date} asOf={asOf} /></td>
                          <td className="px-2 py-1.5"><StatusChip status={l.stock_status} title={`source code ${l.source_status_code || "—"}`} /></td>
                          <td className="num px-2 py-1.5 text-right">{qty(l.qty, uom)}</td>
                          <td className="num px-2 py-1.5 text-right">{usd(l.value_usd)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : <p className="rounded-lg border border-dashed border-border px-3 py-2 text-ui-xs text-muted-foreground" data-testid="lots-note">{d.lots_note || "No lots for this row."}</p>}
              {d.lots.length > 0 && d.lots_note && <p className="mt-1 text-ui-2xs text-muted-foreground">{d.lots_note}</p>}
            </section>
          </>
        )}
    </SideDrawer>
  );
}

import { CalendarClock, Clock, LayoutDashboard, PackageCheck, PackageX, Percent, Building2, Boxes, CircleDollarSign } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  BarList, Card, EmptyState, ErrorState, KpiTile, PageHeader, Segmented, SkeletonCard, SkeletonTiles, SplitBar, StatusChip,
} from "../../components";
import { TrendChart } from "../../components/TrendChart";
import { SERIES } from "../../components/chartTheme";
import { useAppState, useGlobalQuery, useWindow } from "../../context/AppState";
import { ApiState, useApi } from "../../hooks/useApi";
import { withQuery, worstSource } from "../../lib/api";
import { CATEGORIES, CATEGORY_LABEL, HOLDING_LABEL, erpName, erpShort, sourcesOf, statusesOf } from "../../lib/erp";
import { date, num, pct, qtyCompact, shortDate, usd } from "../../lib/format";
import type { MatrixCell, Overview as OverviewT, Trend } from "../../lib/types";

const ratio = (n: number, d: number) => (d > 0 ? n / d : null);

export default function Overview() {
  const q = useGlobalQuery();
  const win = useWindow(90);
  const ov = useApi<OverviewT>(withQuery("/overview", q));
  const tr = useApi<Trend>(withQuery("/trend", { from: win.from, to: win.to, source_system: q.source_system, category: q.category }));
  const source = worstSource(ov.source, tr.source);
  const d = ov.data;

  return (
    <div data-testid="overview-page" className="space-y-5">
      <PageHeader title="Inventory Overview" icon={<LayoutDashboard size={18} />} source={source}
        eyebrow={d?.date ? `Snapshot ${date(d.date)}` : undefined}
        why="On hand versus nettable inventory for one snapshot date across the six ERPs — what can be counted as supply, what is blocked, and which ERP fed the day." />
      {ov.error && !d ? (
        <ErrorState title="The overview could not load" error={ov.error} onRetry={ov.reload} />
      ) : !d ? (
        <><SkeletonTiles count={7} /><div className="grid gap-4 xl:grid-cols-3"><SkeletonCard lines={8} className="xl:col-span-2" /><SkeletonCard lines={8} /></div></>
      ) : d.kpis.rows === 0 && d.matrix.length === 0 ? (
        <EmptyState title="No inventory for this date and these filters"
          message={source?.detail ? `${source.detail}` : "Pick another snapshot date or clear the ERP / category filters."} />
      ) : (
        <OverviewBody data={d} trend={tr} />
      )}
    </div>
  );
}

function OverviewBody({ data, trend }: { data: OverviewT; trend: ApiState<Trend> }) {
  const { meta } = useAppState();
  const k = data.kpis;
  const statuses = statusesOf(meta);
  const nonNettable = data.by_status
    .filter((s) => s.stock_status !== "AVAILABLE" && (s.qty !== 0 || s.value_usd_est !== 0))
    .sort((a, b) => (statuses.find((x) => x.stock_status === a.stock_status)?.precedence ?? 99) - (statuses.find((x) => x.stock_status === b.stock_status)?.precedence ?? 99));
  const holding = data.by_holding;
  const consign = holding.find((h) => h.holding_type === "CUSTOMER_CONSIGNMENT");
  const internal = holding.find((h) => h.holding_type === "INTERNAL");

  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-7" data-testid="kpis">
        <KpiTile label="On hand" value={usd(k.on_hand_value_usd)} icon={<CircleDollarSign size={14} />} testId="kpi-on-hand"
          definition="Σ owned quantity in every stock status × standard cost × FX on the snapshot date (USD)." hint={`${num(k.rows)} fact rows`} />
        <KpiTile label="Nettable" value={usd(k.nettable_value_usd)} icon={<PackageCheck size={14} />} testId="kpi-nettable" tone="success"
          definition="Value of the quantity whose (ERP, holding type, stock status) is nettable under the rule version in force." />
        <KpiTile label="Non-nettable" value={usd(k.non_nettable_value_usd)} icon={<PackageX size={14} />} testId="kpi-non-nettable"
          definition="On hand − nettable: expired, blocked, on hold, in inspection, restricted, returns, in transit, non-nettable locations and WIP in process (under the current rules)." />
        <KpiTile label="Nettable %" value={pct(k.nettable_pct)} icon={<Percent size={14} />} testId="kpi-nettable-pct"
          definition="Share of on hand that counts as nettable supply." hint={`rule version ${meta?.rule_version ?? "—"}`} />
        <KpiTile label="Expiring ≤ 30 days" value={qtyCompact(k.expiring_30d_qty)} icon={<CalendarClock size={14} />} testId="kpi-expiring"
          tone={k.expiring_30d_qty > 0 ? "warning" : "default"}
          definition="Nettable quantity in lots that expire within 30 days after the snapshot date (primary UOM, summed across items)." hint="quantity, primary UOM" />
        <KpiTile label="Customers" value={num(k.customers)} icon={<Building2 size={14} />} to="/customers" testId="kpi-customers"
          definition="Distinct customer keys holding stock (consignment customers plus one company-held member per ERP)." />
        <KpiTile label="Items" value={num(k.items)} icon={<Boxes size={14} />} to="/items" testId="kpi-items" definition="Distinct item keys with a fact row on this date." />
      </div>

      <FreshnessStrip data={data} />

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2" title="ERP × category" subtitle="Nettable / on hand (USD) and nettable %. Click a cell to open those rows in the Snapshot Explorer." testId="matrix-card">
          <CategoryMatrix cells={data.matrix} />
        </Card>
        <Card title="Non-nettable by stock status" subtitle="Estimated value by conformed status (precedence order); Available is the nettable status under the default rules." testId="by-status-card">
          {nonNettable.length ? (
            <BarList testId="by-status" data={nonNettable.map((s) => ({
              key: s.stock_status, label: s.label || s.stock_status, value: s.value_usd_est, valueText: usd(s.value_usd_est), sub: qtyCompact(s.qty),
              color: s.stock_status === "EXPIRED" || s.stock_status === "BLOCKED" ? "hsl(var(--destructive))" : s.stock_status === "WIP_IN_PROCESS" ? "hsl(var(--violet))" : "hsl(var(--warning))",
              title: `${s.stock_status}: ${usd(s.value_usd_est)} · ${qtyCompact(s.qty)}`,
            }))} />
          ) : <EmptyState compact title="Nothing non-nettable" message="Every unit on hand is in a nettable status." />}
        </Card>
      </div>

      <TrendCard trend={trend} />

      <Card title="Consignment vs internal" subtitle="Who holds the stock: field consignment at customers versus company-held plants and DCs." testId="holding-card">
        {holding.length ? (
          <div className="grid gap-5 md:grid-cols-2">
            <div>
              <div className="mb-2 text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">On hand value</div>
              <SplitBar label="On hand by holding type" testId="holding-on-hand" parts={[
                { key: "CUSTOMER_CONSIGNMENT", label: HOLDING_LABEL.CUSTOMER_CONSIGNMENT, value: consign?.on_hand_value_usd ?? 0, valueText: usd(consign?.on_hand_value_usd), color: "hsl(var(--primary))" },
                { key: "INTERNAL", label: HOLDING_LABEL.INTERNAL, value: internal?.on_hand_value_usd ?? 0, valueText: usd(internal?.on_hand_value_usd), color: "hsl(var(--db-teal))" },
              ]} />
            </div>
            <div>
              <div className="mb-2 text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Nettable value</div>
              <SplitBar label="Nettable by holding type" testId="holding-nettable" parts={[
                { key: "CUSTOMER_CONSIGNMENT", label: HOLDING_LABEL.CUSTOMER_CONSIGNMENT, value: consign?.nettable_value_usd ?? 0, valueText: usd(consign?.nettable_value_usd), color: "hsl(var(--primary))" },
                { key: "INTERNAL", label: HOLDING_LABEL.INTERNAL, value: internal?.nettable_value_usd ?? 0, valueText: usd(internal?.nettable_value_usd), color: "hsl(var(--db-teal))" },
              ]} />
            </div>
          </div>
        ) : <EmptyState compact title="No holding split for this selection" />}
      </Card>
    </>
  );
}

function FreshnessStrip({ data }: { data: OverviewT }) {
  const { meta } = useAppState();
  const order = sourcesOf(meta).map((s) => s.source_system);
  const rows = [...data.freshness].sort((a, b) => order.indexOf(a.source_system) - order.indexOf(b.source_system));
  if (!rows.length) return null;
  return (
    <div className="glass flex flex-wrap items-center gap-2 rounded-xl px-3 py-2.5" data-testid="freshness">
      <span className="inline-flex items-center gap-1.5 text-ui-2xs font-bold uppercase tracking-[0.14em] text-muted-foreground"><Clock size={12} /> Freshness</span>
      {rows.map((f) => {
        const label = f.status === "OK" ? "fresh" : f.status === "CARRIED_FORWARD" ? "carried forward" : f.status === "MISSING" ? "missing" : f.status.toLowerCase();
        return (
          <span key={f.source_system} data-testid="freshness-chip" data-status={f.status}
            title={`${erpName(f.source_system, meta)} — ${label}; effective extract ${f.effective_extract_date ? date(f.effective_extract_date) : "none"}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border/80 bg-background/40 px-2 py-1 text-ui-xs">
            <span className="font-semibold">{erpShort(f.source_system)}</span>
            <StatusChip status={f.status} label={label} />
            <span className="font-mono text-ui-2xs text-muted-foreground">{f.effective_extract_date ? shortDate(f.effective_extract_date) : "no extract"}</span>
          </span>
        );
      })}
    </div>
  );
}

function CategoryMatrix({ cells }: { cells: MatrixCell[] }) {
  const { meta } = useAppState();
  const navigate = useNavigate();
  const cats: string[] = meta?.categories?.length ? meta.categories : [...CATEGORIES];
  const erps = sourcesOf(meta).map((s) => s.source_system).filter((e) => cells.some((c) => c.source_system === e));
  const at = (e: string, c: string) => cells.find((x) => x.source_system === e && x.category === c);
  const sum = (xs: MatrixCell[]) => xs.reduce((s, x) => ({ on: s.on + x.on_hand_value_usd, net: s.net + x.nettable_value_usd }), { on: 0, net: 0 });
  const open = (e: string, c?: string) => navigate(withQuery("/snapshot", { source_system: e, category: c }));
  if (!erps.length) return <EmptyState compact title="No ERP × category cells for this selection" />;
  const tone = (p: number | null) => (p === null ? "transparent" : `color-mix(in srgb, ${p >= 0.85 ? "hsl(var(--success))" : p >= 0.7 ? "hsl(var(--warning))" : "hsl(var(--destructive))"} ${Math.round(8 + (1 - Math.min(1, p)) * 22)}%, transparent)`);
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-separate border-spacing-1 text-ui-xs" data-testid="matrix" aria-label="Nettable and on hand by ERP and category">
        <thead>
          <tr className="text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">
            <th scope="col" className="px-2 py-1 text-left">ERP</th>
            {cats.map((c) => <th scope="col" key={c} className="px-2 py-1 text-right" title={CATEGORY_LABEL[c]}>{c} <span className="font-normal normal-case">· {CATEGORY_LABEL[c] ?? c}</span></th>)}
            <th scope="col" className="px-2 py-1 text-right">All</th>
          </tr>
        </thead>
        <tbody>
          {erps.map((e) => {
            const row = sum(cells.filter((x) => x.source_system === e));
            return (
              <tr key={e}>
                <th scope="row" className="whitespace-nowrap px-2 py-1 text-left font-semibold">{erpName(e, meta)}</th>
                {cats.map((c) => {
                  const x = at(e, c);
                  if (!x) return <td key={c} className="rounded-md px-2 py-2 text-right text-muted-foreground">—</td>;
                  const p = x.nettable_pct ?? ratio(x.nettable_value_usd, x.on_hand_value_usd);
                  const p01 = p !== null && p > 1 ? p / 100 : p;
                  return (
                    <td key={c} className="p-0">
                      <button type="button" onClick={() => open(e, c)} data-testid={`matrix-cell-${e}-${c}`} title={c === "WIP" ? "Work in process is in production — not nettable under the default rules" : undefined}
                        aria-label={`${erpName(e, meta)} ${c}: nettable ${usd(x.nettable_value_usd)} of ${usd(x.on_hand_value_usd)} on hand (${pct(p)}). Open in the Snapshot Explorer`}
                        className="w-full rounded-md border border-border/60 px-2 py-1.5 text-right transition hover:border-primary/60 hover:shadow" style={{ background: c === "WIP" ? "color-mix(in srgb, hsl(var(--violet)) 10%, transparent)" : tone(p01) }}>
                        <span className="num block text-ui-sm font-medium">{usd(x.nettable_value_usd)} <span className="text-muted-foreground">/ {usd(x.on_hand_value_usd)}</span></span>
                        <span className="num block text-ui-2xs text-muted-foreground">{pct(p)} nettable</span>
                      </button>
                    </td>
                  );
                })}
                <td className="px-2 py-1 text-right">
                  <button type="button" onClick={() => open(e)} className="num rounded px-1 text-ui-sm font-semibold hover:text-primary" title={`All ${erpName(e, meta)} rows`}>
                    {usd(row.net)} <span className="text-muted-foreground">/ {usd(row.on)}</span>
                  </button>
                  <div className="num text-ui-2xs text-muted-foreground">{pct(ratio(row.net, row.on))}</div>
                </td>
              </tr>
            );
          })}
        </tbody>
        <tfoot>
          <tr className="font-semibold">
            <th scope="row" className="px-2 py-1 text-left">All ERPs</th>
            {cats.map((c) => {
              const t = sum(cells.filter((x) => x.category === c));
              return <td key={c} className="num px-2 py-1 text-right">{usd(t.net)} <span className="text-muted-foreground">/ {usd(t.on)}</span><div className="text-ui-2xs font-normal text-muted-foreground">{pct(ratio(t.net, t.on))}</div></td>;
            })}
            {(() => { const t = sum(cells); return <td className="num px-2 py-1 text-right" data-testid="matrix-total">{usd(t.net)} <span className="text-muted-foreground">/ {usd(t.on)}</span><div className="text-ui-2xs font-normal text-muted-foreground">{pct(ratio(t.net, t.on))}</div></td>; })()}
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function TrendCard({ trend }: { trend: ApiState<Trend> }) {
  const { meta } = useAppState();
  const [view, setView] = useState<"total" | "erp">("total");
  const series = trend.data?.series ?? [];
  const cf = series.filter((s) => s.carried_forward).map((s) => s.date);
  const byErp = useMemo(() => {
    const rows = trend.data?.by_source ?? [];
    const dates = [...new Set(rows.map((r) => r.date))].sort();
    return dates.map((dt) => Object.fromEntries([["date", dt], ...rows.filter((r) => r.date === dt).map((r) => [r.source_system, r.on_hand_value_usd])]));
  }, [trend.data]);
  const erps = sourcesOf(meta).map((s) => s.source_system).filter((e) => (trend.data?.by_source ?? []).some((r) => r.source_system === e));
  return (
    <Card title="90-day trend" testId="trend-card"
      subtitle={<>On hand vs nettable value per snapshot date (semi-additive: each point is one day, never a sum of days).{cf.length > 0 && <> Amber markers: a carried-forward extract (<span data-testid="cf-dates">{cf.map(shortDate).join(", ")}</span>).</>}</>}
      actions={<Segmented label="Trend view" value={view} onChange={setView} options={[{ value: "total", label: "On hand vs nettable" }, { value: "erp", label: "On hand by ERP" }]} />}>
      {trend.error && !trend.data ? <ErrorState compact title="The trend could not load" error={trend.error} onRetry={trend.reload} />
        : trend.loading && !trend.data ? <div className="skeleton h-[260px] rounded-lg" role="status" aria-label="Loading data…" />
        : series.length === 0 ? <EmptyState compact title="No trend for this window" message={trend.source?.detail || "No daily aggregates in the 90 days before this date."} />
        : view === "total" ? (
          <TrendChart data={series} kind="area" legend yFormat={(v) => usd(v)} height={280}
            series={[{ key: "on_hand_value_usd", label: "On hand (USD)", color: "hsl(var(--primary))", kind: "area" }, { key: "nettable_value_usd", label: "Nettable (USD)", color: "hsl(var(--success))" }, { key: "non_nettable_value_usd", label: "Non-nettable (USD)", color: "hsl(var(--warning))", dashed: true }]}
            markers={cf.map((dt, i) => ({ x: dt, label: i === 0 ? "carried forward" : "", color: "hsl(var(--warning))" }))} />
        ) : (
          <TrendChart data={byErp} legend yFormat={(v) => usd(v)} height={280}
            series={erps.map((e, i) => ({ key: e, label: erpShort(e), color: SERIES[i % SERIES.length] }))}
            markers={cf.map((dt, i) => ({ x: dt, label: i === 0 ? "carried forward" : "", color: "hsl(var(--warning))" }))} />
        )}
    </Card>
  );
}

import { Download, RotateCcw, Search, Table2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Card, Column, DataTable, EmptyState, ErpBadge, ErrorState, PageHeader, Pagination, SkeletonCard, StatusChip } from "../../components";
import { useAppState } from "../../context/AppState";
import { useApi, useDebounced } from "../../hooks/useApi";
import { CATEGORIES, CATEGORY_LABEL, HOLDINGS, HOLDING_LABEL, erpShort, keyTail, sourcesOf } from "../../lib/erp";
import { date, num, qty, usd } from "../../lib/format";
import type { FactRow, SnapshotPage } from "../../lib/types";
import { exportPath, ExplorerFilters, filtersFrom, PAGE_SIZES, snapshotPath, toSearch } from "./query";
import { RowDrawer, RowKey } from "./RowDrawer";

const CHIP = "inline-flex items-center rounded-full border px-2.5 py-0.5 text-ui-xs font-semibold transition";
const ON = "border-primary/60 bg-primary/15 text-foreground";
const OFF = "border-border text-muted-foreground hover:border-foreground/30 hover:text-foreground";
const INPUT = "h-8 w-full rounded-lg border border-input bg-background/60 px-2.5 text-ui-sm outline-none focus:border-ring";

export default function SnapshotExplorer() {
  const { meta, date: pickedDate, erps: globalErps, categories: globalCats } = useAppState();
  const [sp, setSp] = useSearchParams();
  const f = useMemo(() => filtersFrom(sp), [sp]);
  const update = (patch: Partial<ExplorerFilters>, resetPage = true) => {
    const next = { ...f, ...patch, ...(resetPage && !("page" in patch) ? { page: 1 } : {}) };
    setSp(new URLSearchParams(toSearch(next).replace(/^\?/, "")), { replace: true });
  };

  // First visit without ERP / category in the URL: start from the global filter chips.
  const seeded = useRef(false);
  useEffect(() => {
    if (seeded.current) return;
    seeded.current = true;
    if (!sp.has("source_system") && !sp.has("category") && (globalErps.length || globalCats.length)) update({ source_system: globalErps, category: globalCats });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Text filters: type freely, query after 300 ms.
  const [customer, setCustomer] = useState(f.customer);
  const [item, setItem] = useState(f.item);
  const dc = useDebounced(customer, 300);
  const di = useDebounced(item, 300);
  useEffect(() => { if (dc !== f.customer) update({ customer: dc }); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [dc]);
  useEffect(() => { if (di !== f.item) update({ item: di }); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [di]);
  useEffect(() => { setCustomer(f.customer); setItem(f.item); }, [f.customer, f.item]);

  const day = pickedDate ?? undefined;
  const q = useApi<SnapshotPage>(snapshotPath(f, day));
  const [drawer, setDrawer] = useState<RowKey | null>(null);
  const d = q.data;
  const rows = d?.rows ?? [];
  const toggle = (xs: string[], x: string) => (xs.includes(x) ? xs.filter((v) => v !== x) : [...xs, x]);
  const keyOf = (r: FactRow) => `${r.source_system}|${r.customer_key}|${r.item_key}|${r.inventory_category}`;
  const t = d?.totals;

  const columns: Column<FactRow>[] = [
    { key: "source_system", header: "ERP", render: (r) => <ErpBadge code={r.source_system} meta={meta} />, footer: "Totals" },
    { key: "customer_name", header: "Customer", render: (r) => (
      <span className="block max-w-[15rem]"><span className="block truncate font-medium" title={r.customer_name}>{r.customer_name ?? keyTail(r.customer_key)}</span>
        <span className="block truncate font-mono text-ui-2xs text-muted-foreground">{keyTail(r.customer_key)}</span></span>
    ), footer: d ? `${num(d.total)} rows` : "" },
    { key: "item_number", header: "Item", render: (r) => (
      <span className="block max-w-[16rem]"><span className="block truncate font-mono font-medium">{r.item_number ?? keyTail(r.item_key)}</span>
        <span className="block truncate text-ui-2xs text-muted-foreground" title={r.item_description}>{r.item_description}</span></span>
    ) },
    { key: "inventory_category", header: "Cat.", title: "Inventory category", render: (r) => <span className="font-mono" title={CATEGORY_LABEL[r.inventory_category]}>{r.inventory_category}</span> },
    { key: "holding_type", header: "Holding", render: (r) => <span className="text-ui-xs">{r.holding_type === "CUSTOMER_CONSIGNMENT" ? "Consignment" : "Internal"}</span> },
    { key: "on_hand_qty", header: "On hand", align: "right", mono: true, render: (r) => qty(r.on_hand_qty, r.uom), footer: qty(t?.on_hand_qty) },
    { key: "nettable_qty", header: "Nettable", align: "right", mono: true, render: (r) => qty(r.nettable_qty, r.uom), footer: qty(t?.nettable_qty) },
    { key: "non_nettable_qty", header: "Non-nettable", align: "right", mono: true, render: (r) => <span className={r.non_nettable_qty > 0 ? "text-warning" : ""}>{qty(r.non_nettable_qty, r.uom)}</span>, footer: qty(t?.non_nettable_qty) },
    { key: "expiring_30d_qty", header: "Exp. ≤30d", title: "Nettable quantity expiring within 30 days", align: "right", mono: true, render: (r) => (r.expiring_30d_qty ? <span className="text-warning">{qty(r.expiring_30d_qty)}</span> : <span className="text-muted-foreground">0</span>) },
    { key: "on_hand_value_usd", header: "On hand $", align: "right", format: "usd", footer: usd(t?.on_hand_value_usd) },
    { key: "nettable_value_usd", header: "Nettable $", align: "right", format: "usd", footer: usd(t?.nettable_value_usd) },
    { key: "rule_version", header: "Flags", sortable: false, render: (r) => (
      <span className="flex flex-wrap gap-1">
        <span className="rounded border border-border px-1 font-mono text-ui-2xs text-muted-foreground" title="Rule version the row was computed with">v{r.rule_version}</span>
        {r.is_carried_forward && <StatusChip status="CARRIED_FORWARD" label="CF" title={`Carried forward from the ${r.effective_extract_date} extract`} />}
      </span>
    ) },
  ];

  const sources = sourcesOf(meta);
  const cats: string[] = meta?.categories?.length ? meta.categories : [...CATEGORIES];
  const holdings: string[] = meta?.holding_types?.length ? meta.holding_types : [...HOLDINGS];
  const anyFilter = f.source_system.length || f.category.length || f.holding || f.customer || f.item || f.non_nettable_only;

  return (
    <div data-testid="snapshot-page" className="space-y-4">
      <PageHeader title="Snapshot Explorer" icon={<Table2 size={18} />} source={q.source}
        eyebrow={d?.date ? `Snapshot ${date(d.date)}` : undefined}
        why="The fact itself at customer × item grain: filter, sort and page on the server, export what you see, and open a row for its stock statuses, 90-day history and lots."
        actions={
          <a href={exportPath(f, day)} download data-testid="export-csv"
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card/60 px-3 py-1.5 text-ui-sm font-semibold hover:bg-accent">
            <Download size={14} /> Export CSV
          </a>
        } />

      <Card testId="explorer-filters" bodyClassName="space-y-3">
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="ERP filter">
          <span className="mr-1 w-20 text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">ERP</span>
          <button type="button" aria-pressed={!f.source_system.length} onClick={() => update({ source_system: [] })} className={`${CHIP} ${!f.source_system.length ? ON : OFF}`}>All</button>
          {sources.map((s) => (
            <button key={s.source_system} type="button" aria-pressed={f.source_system.includes(s.source_system)} title={s.source_name}
              data-testid={`f-erp-${s.source_system}`} onClick={() => update({ source_system: toggle(f.source_system, s.source_system) })}
              className={`${CHIP} ${f.source_system.includes(s.source_system) ? ON : OFF}`}>{erpShort(s.source_system)}</button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Category filter">
          <span className="mr-1 w-20 text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Category</span>
          <button type="button" aria-pressed={!f.category.length} onClick={() => update({ category: [] })} className={`${CHIP} ${!f.category.length ? ON : OFF}`}>All</button>
          {cats.map((c) => (
            <button key={c} type="button" aria-pressed={f.category.includes(c)} title={CATEGORY_LABEL[c]} data-testid={`f-cat-${c}`}
              onClick={() => update({ category: toggle(f.category, c) })} className={`${CHIP} ${f.category.includes(c) ? ON : OFF}`}>{c} · {CATEGORY_LABEL[c] ?? c}</button>
          ))}
        </div>
        <div className="grid gap-3 md:grid-cols-[minmax(0,12rem)_1fr_1fr_auto_auto] md:items-end">
          <label className="block">
            <span className="mb-1 block text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Holding</span>
            <select name="holding" value={f.holding} onChange={(e) => update({ holding: e.target.value })} className={INPUT} data-testid="f-holding">
              <option value="">All holding types</option>
              {holdings.map((h) => <option key={h} value={h}>{HOLDING_LABEL[h] ?? h}</option>)}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Customer</span>
            <span className="relative block"><Search size={13} className="pointer-events-none absolute left-2.5 top-2.5 text-muted-foreground" />
              <input type="search" name="customer" value={customer} onChange={(e) => setCustomer(e.target.value)} placeholder="Name or key, e.g. Northlake" className={`${INPUT} pl-7`} data-testid="f-customer" /></span>
          </label>
          <label className="block">
            <span className="mb-1 block text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Item</span>
            <span className="relative block"><Search size={13} className="pointer-events-none absolute left-2.5 top-2.5 text-muted-foreground" />
              <input type="search" name="item" value={item} onChange={(e) => setItem(e.target.value)} placeholder="Number, description or key" className={`${INPUT} pl-7`} data-testid="f-item" /></span>
          </label>
          <label className="flex h-8 items-center gap-2 text-ui-sm">
            <input type="checkbox" name="non_nettable_only" checked={f.non_nettable_only} onChange={(e) => update({ non_nettable_only: e.target.checked })} className="h-4 w-4 accent-[hsl(var(--primary))]" data-testid="f-nn" />
            Non-nettable only
          </label>
          <button type="button" disabled={!anyFilter} onClick={() => { setCustomer(""); setItem(""); update({ source_system: [], category: [], holding: "", customer: "", item: "", non_nettable_only: false }); }}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border px-3 text-ui-xs font-semibold hover:bg-accent disabled:opacity-40" data-testid="f-reset">
            <RotateCcw size={13} /> Reset
          </button>
        </div>
      </Card>

      <Card testId="explorer-table" bodyClassName="space-y-3">
        {q.error && !d ? <ErrorState title="The snapshot could not load" error={q.error} onRetry={q.reload} />
          : !d ? <SkeletonCard lines={10} />
          : (
            <>
              <Pagination page={f.page} pageSize={f.page_size} total={d.total} sizes={[...PAGE_SIZES]}
                onPage={(p) => update({ page: p }, false)} onPageSize={(s) => update({ page_size: s })} />
              <div className={q.loading ? "opacity-60 transition-opacity" : "transition-opacity"} aria-busy={q.loading}>
                <DataTable columns={columns} rows={rows} rowKey={keyOf} footer dense maxHeight="62vh" caption="Inventory snapshot rows"
                  sort={f.sort ? { key: f.sort, dir: f.dir } : null}
                  onSortChange={(s) => update({ sort: s?.key ?? null, dir: s?.dir ?? "desc" })}
                  selectedKey={drawer ? `${drawer.source_system}|${drawer.customer_key}|${drawer.item_key}|${drawer.category}` : null}
                  onRowClick={(r) => setDrawer({ source_system: r.source_system, customer_key: r.customer_key, item_key: r.item_key, category: r.inventory_category, date: r.snapshot_date ?? d.date, preview: r })}
                  empty={<EmptyState title="No rows match these filters" message={q.source?.detail && q.source.tier === "snapshot" ? q.source.detail : "Clear a filter or pick another snapshot date."} />} />
              </div>
            </>
          )}
      </Card>
      <RowDrawer target={drawer} onClose={() => setDrawer(null)} />
    </div>
  );
}

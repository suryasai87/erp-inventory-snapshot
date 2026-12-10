import { Boxes, Globe2, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Card, Column, DataTable, EmptyState, ErpBadge, ErrorState, MultiSparkline, PageHeader, Pagination, SideDrawer, SkeletonCard, SourcePill,
} from "../../components";
import { useAppState, useGlobalQuery } from "../../context/AppState";
import { useApi, useDebounced } from "../../hooks/useApi";
import { withQuery } from "../../lib/api";
import { CATEGORY_LABEL, HOLDING_LABEL, keyTail } from "../../lib/erp";
import { num, qty, shortDate, usd } from "../../lib/format";
import type { FactRow, ItemDetail as ItemDetailT, ItemList, ItemRow } from "../../lib/types";

const INPUT = "h-9 w-full rounded-lg border border-input bg-background/60 px-2.5 text-ui-sm outline-none focus:border-ring";

export default function Items() {
  const { meta } = useAppState();
  const g = useGlobalQuery();
  const [sp, setSp] = useSearchParams();
  const [text, setText] = useState(sp.get("q") ?? "");
  const qText = useDebounced(text, 300);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(50);
  const selected = sp.get("item");
  const set = (k: string, v: string | null) => {
    const next = new URLSearchParams(sp);
    if (v === null || v === "") next.delete(k); else next.set(k, v);
    setSp(next, { replace: true });
  };
  useEffect(() => { setPage(1); if ((sp.get("q") ?? "") !== qText) set("q", qText); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [qText]);
  useEffect(() => { setPage(1); }, [g.source_system, g.category, g.date]);

  const list = useApi<ItemList>(withQuery("/items", { date: g.date, source_system: g.source_system, category: g.category, q: qText, page, page_size: size }));
  const d = list.data;
  const columns: Column<ItemRow>[] = [
    { key: "item_number", header: "Item", render: (r) => (
      <span className="block max-w-[20rem]"><span className="block font-mono font-medium">{r.item_number}</span>
        <span className="block truncate text-ui-2xs text-muted-foreground" title={r.item_description}>{r.item_description}</span></span>
    ) },
    { key: "source_system", header: "ERP", render: (r) => <ErpBadge code={r.source_system} meta={meta} /> },
    { key: "inventory_category", header: "Category", render: (r) => <span title={CATEGORY_LABEL[r.inventory_category]}><span className="font-mono">{r.inventory_category}</span> <span className="text-ui-2xs text-muted-foreground">{CATEGORY_LABEL[r.inventory_category]}</span></span> },
    { key: "franchise", header: "Franchise", render: (r) => r.franchise ?? "—" },
    { key: "global_item_id", header: "Global id", render: (r) => r.global_item_id ? <span className="font-mono text-ui-xs">{r.global_item_id}</span> : <span className="text-muted-foreground">—</span> },
    { key: "customers", header: "Customers", format: "num" },
    { key: "on_hand_qty", header: "On hand", format: "qty" },
    { key: "nettable_qty", header: "Nettable", format: "qty" },
    { key: "on_hand_value_usd", header: "On hand $", format: "usd" },
    { key: "nettable_value_usd", header: "Nettable $", format: "usd" },
  ];
  return (
    <div data-testid="items-page" className="space-y-4">
      <PageHeader title="Items" icon={<Boxes size={18} />} source={list.source}
        why="Implants, instruments, kits, bar stock and in-process components: where each is held, how much is nettable, the same global item across ERPs, and its 90-day history." />
      <Card bodyClassName="space-y-3" testId="items-list">
        <label className="block max-w-xl">
          <span className="mb-1 block text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Search items</span>
          <span className="relative block"><Search size={14} className="pointer-events-none absolute left-2.5 top-2.5 text-muted-foreground" />
            <input type="search" name="q" value={text} onChange={(e) => setText(e.target.value)} placeholder="Item number, description or global id (e.g. hip stem, GI-10001)" className={`${INPUT} pl-8`} data-testid="item-search" /></span>
        </label>
        {list.error && !d ? <ErrorState title="Items could not load" error={list.error} onRetry={list.reload} />
          : !d ? <SkeletonCard lines={8} />
          : (
            <>
              <Pagination page={page} pageSize={size} total={d.total} onPage={setPage} onPageSize={(s) => { setSize(s); setPage(1); }} />
              <DataTable columns={columns} rows={d.rows} rowKey={(r) => `${r.item_key}|${r.inventory_category}`} dense maxHeight="60vh" caption="Items"
                initialSort={{ key: "on_hand_value_usd", dir: "desc" }} selectedKey={selected ? rowsKey(d.rows, selected) : null}
                onRowClick={(r) => set("item", r.item_key)}
                empty={<EmptyState title="No items match" message={qText ? `Nothing matches “${qText}”.` : list.source?.detail || "No items for these filters on this date."} />} />
            </>
          )}
      </Card>
      <ItemDrawer itemKey={selected} onClose={() => set("item", null)} onOpen={(k) => set("item", k)} />
    </div>
  );
}

const rowsKey = (rows: ItemRow[], key: string) => {
  const r = rows.find((x) => x.item_key === key);
  return r ? `${r.item_key}|${r.inventory_category}` : null;
};

function ItemDrawer({ itemKey, onClose, onOpen }: { itemKey: string | null; onClose: () => void; onOpen: (k: string) => void }) {
  const { meta, date: picked } = useAppState();
  const q = useApi<ItemDetailT>(itemKey ? withQuery(`/items/${encodeURIComponent(itemKey)}`, { date: picked ?? undefined }) : null);
  const d = q.loading ? null : q.data;
  const it = d?.item;
  const k = d?.kpis ?? {};
  const uom = it?.uom ?? null;
  const globalRows = d?.global ?? [];
  const gTotal = globalRows.reduce((s, x) => ({ on: s.on + (x.on_hand_qty ?? 0), net: s.net + (x.nettable_qty ?? 0), val: s.val + (x.on_hand_value_usd ?? 0) }), { on: 0, net: 0, val: 0 });
  const byCustCols: Column<FactRow>[] = [
    { key: "customer_name", header: "Customer", render: (r) => <span className="block max-w-[16rem]"><span className="block truncate font-medium">{r.customer_name ?? keyTail(r.customer_key)}</span><span className="block font-mono text-ui-2xs text-muted-foreground">{r.customer_key}</span></span> },
    { key: "holding_type", header: "Holding", render: (r) => <span className="text-ui-xs">{HOLDING_LABEL[r.holding_type] ?? r.holding_type}</span> },
    { key: "inventory_category", header: "Cat.", render: (r) => <span className="font-mono">{r.inventory_category}</span> },
    { key: "on_hand_qty", header: "On hand", align: "right", mono: true, render: (r) => qty(r.on_hand_qty, r.uom) },
    { key: "nettable_qty", header: "Nettable", align: "right", mono: true, render: (r) => qty(r.nettable_qty, r.uom) },
    { key: "on_hand_value_usd", header: "Value", format: "usd" },
  ];
  return (
    <SideDrawer open={!!itemKey} onClose={onClose} testId="item-drawer" width={780}
      title={<span><span className="font-mono">{it?.item_number ?? keyTail(itemKey)}</span>{it?.item_description ? ` · ${it.item_description}` : ""}</span>}
      subtitle={<span className="flex flex-wrap items-center gap-2">
        {it && <ErpBadge code={it.source_system} meta={meta} full />}
        <span className="font-mono">{itemKey}</span>
        {it && <span>· {CATEGORY_LABEL[it.inventory_category] ?? it.inventory_category}{it.franchise ? ` · ${it.franchise}` : ""}{uom ? ` · ${uom}` : ""}</span>}
      </span>}
      actions={<SourcePill source={q.source} />}>
      {q.error && !q.data ? <ErrorState compact title="This item could not load" error={q.error} onRetry={q.reload} />
        : !d ? <SkeletonCard lines={8} />
        : !it ? <EmptyState compact title="Item not found on this date" message={d.source?.detail} />
        : (
          <>
            <section className="grid grid-cols-2 gap-2 sm:grid-cols-4" data-testid="item-kpis">
              {([["On hand", qty(k.on_hand_qty, uom), usd(k.on_hand_value_usd)], ["Nettable", qty(k.nettable_qty, uom), usd(k.nettable_value_usd)],
                ["Expiring ≤ 30 d", qty(k.expiring_30d_qty, uom), ""], ["Customers", num(k.customers ?? d.by_customer.length), ""]] as const).map(([l, v, s]) => (
                <div key={l} className="rounded-lg border border-border/80 bg-background/40 px-3 py-2">
                  <div className="text-ui-2xs font-semibold uppercase tracking-wide text-muted-foreground">{l}</div>
                  <div className="num text-ui-lg font-medium">{v}</div>
                  {s && <div className="num text-ui-2xs text-muted-foreground">{s}</div>}
                </div>
              ))}
            </section>
            <section data-testid="item-global">
              <h3 className="mb-1 flex items-center gap-1.5 text-ui-sm font-bold"><Globe2 size={14} className="text-primary" /> Global rollup across ERPs</h3>
              <p className="mb-2 text-ui-xs text-muted-foreground">Same governed <span className="font-mono">{it.global_item_id ?? "global_item_id"}</span> — each ERP numbers the item its own way.</p>
              {globalRows.length ? (
                <table className="w-full text-ui-xs" aria-label="Global rollup">
                  <thead><tr className="text-left text-ui-2xs uppercase tracking-wide text-muted-foreground"><th className="py-1">ERP</th><th className="py-1">Item number</th><th className="py-1 text-right">On hand</th><th className="py-1 text-right">Nettable</th><th className="py-1 text-right">Value</th></tr></thead>
                  <tbody>
                    {globalRows.map((x) => (
                      <tr key={x.item_key} className="border-t border-border/50" data-testid="global-row">
                        <td className="py-1.5"><ErpBadge code={x.source_system} meta={meta} /></td>
                        <td className="py-1.5">{x.item_key === itemKey ? <span className="font-mono font-semibold">{x.item_number} <span className="font-sans text-ui-2xs font-normal text-muted-foreground">(this item)</span></span>
                          : <button type="button" onClick={() => onOpen(x.item_key)} className="font-mono text-primary hover:underline">{x.item_number}</button>}</td>
                        <td className="num py-1.5 text-right">{qty(x.on_hand_qty, uom)}</td>
                        <td className="num py-1.5 text-right">{qty(x.nettable_qty, uom)}</td>
                        <td className="num py-1.5 text-right">{usd(x.on_hand_value_usd)}</td>
                      </tr>
                    ))}
                  </tbody>
                  {globalRows.length > 1 && (
                    <tfoot><tr className="border-t-2 border-border font-semibold"><td className="py-1.5" colSpan={2}>All ERPs</td><td className="num py-1.5 text-right">{qty(gTotal.on, uom)}</td><td className="num py-1.5 text-right">{qty(gTotal.net, uom)}</td><td className="num py-1.5 text-right">{usd(gTotal.val)}</td></tr></tfoot>
                  )}
                </table>
              ) : <p className="text-ui-xs text-muted-foreground">No cross-reference to other ERPs for this item.</p>}
            </section>
            <section data-testid="item-history">
              <h3 className="mb-2 text-ui-sm font-bold">90 days · on hand vs nettable</h3>
              <MultiSparkline label="Item on hand and nettable over 90 days" series={[
                { key: "on", label: "On hand", color: "hsl(var(--primary))", values: d.history.map((h) => h.on_hand_qty) },
                { key: "net", label: "Nettable", color: "hsl(var(--success))", values: d.history.map((h) => h.nettable_qty) },
              ]} />
              {d.history.length > 1 && <div className="mt-1 flex justify-between font-mono text-ui-2xs text-muted-foreground"><span>{shortDate(d.history[0].date)}</span><span>{shortDate(d.history[d.history.length - 1].date)}</span></div>}
            </section>
            <section>
              <div className="mb-2 flex items-center justify-between gap-2">
                <h3 className="text-ui-sm font-bold">By customer <span className="font-normal text-muted-foreground">· {num(d.by_customer.length)}</span></h3>
                <Link to={withQuery("/snapshot", { item: itemKey, source_system: it.source_system })} className="text-ui-xs font-semibold text-primary hover:underline">Open in Snapshot Explorer →</Link>
              </div>
              <DataTable columns={byCustCols} rows={d.by_customer} rowKey={(r) => `${r.customer_key}|${r.inventory_category}`} dense maxHeight={360} testId="item-by-customer"
                initialSort={{ key: "on_hand_value_usd", dir: "desc" }} empty={<EmptyState compact title="Not held by any customer on this date" />} />
            </section>
          </>
        )}
    </SideDrawer>
  );
}

import { Building2, Link2, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Card, Column, DataTable, EmptyState, ErpBadge, ErrorState, PageHeader, Pagination, SideDrawer, SkeletonCard, SourcePill, StatusChip,
} from "../../components";
import { useAppState, useGlobalQuery } from "../../context/AppState";
import { useApi, useDebounced } from "../../hooks/useApi";
import { withQuery } from "../../lib/api";
import { CATEGORY_LABEL, erpName, keyTail } from "../../lib/erp";
import { date, humanize, num, qty, usd } from "../../lib/format";
import type { CustomerDetail as CustomerDetailT, CustomerList, CustomerRow, FactRow } from "../../lib/types";

const INPUT = "h-9 w-full rounded-lg border border-input bg-background/60 px-2.5 text-ui-sm outline-none focus:border-ring";

export default function Customers() {
  const { meta } = useAppState();
  const g = useGlobalQuery({ category: false });
  const [sp, setSp] = useSearchParams();
  const [text, setText] = useState(sp.get("q") ?? "");
  const qText = useDebounced(text, 300);
  const includeInternal = sp.get("include_internal") === "true";
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(50);
  const selected = sp.get("customer");

  const set = (k: string, v: string | null) => {
    const next = new URLSearchParams(sp);
    if (v === null || v === "") next.delete(k); else next.set(k, v);
    setSp(next, { replace: true });
  };
  useEffect(() => { setPage(1); if ((sp.get("q") ?? "") !== qText) set("q", qText); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [qText]);
  useEffect(() => { setPage(1); }, [includeInternal, g.source_system, g.date]);

  const list = useApi<CustomerList>(withQuery("/customers", { date: g.date, source_system: g.source_system, q: qText, include_internal: includeInternal ? true : undefined, page, page_size: size }));
  const d = list.data;

  const columns: Column<CustomerRow>[] = [
    { key: "customer_name", header: "Customer", render: (r) => (
      <span className="block max-w-[18rem]"><span className="block truncate font-medium">{r.customer_name}</span>
        <span className="block truncate font-mono text-ui-2xs text-muted-foreground">{r.customer_key}</span></span>
    ) },
    { key: "source_system", header: "ERP", render: (r) => <ErpBadge code={r.source_system} meta={meta} /> },
    { key: "global_customer_id", header: "Global id", render: (r) => r.global_customer_id ? <span className="font-mono text-ui-xs" title={r.global_customer_name ?? undefined}>{r.global_customer_id}</span> : <span className="text-muted-foreground">—</span> },
    { key: "customer_type", header: "Type", render: (r) => <StatusChip status={r.customer_type} tone={r.customer_type === "UNRESOLVED" ? "warning" : r.customer_type === "INTERNAL" ? "neutral" : "info"} /> },
    { key: "country", header: "Country", render: (r) => r.country ?? "—" },
    { key: "items", header: "Items", format: "num" },
    { key: "on_hand_value_usd", header: "On hand $", format: "usd" },
    { key: "nettable_value_usd", header: "Nettable $", format: "usd" },
    { key: "expiring_30d_qty", header: "Exp. ≤30d", align: "right", mono: true, render: (r) => r.expiring_30d_qty ? <span className="text-warning">{qty(r.expiring_30d_qty)}</span> : <span className="text-muted-foreground">0</span> },
    { key: "expired_qty", header: "Expired", align: "right", mono: true, render: (r) => r.expired_qty ? <span className="text-destructive">{qty(r.expired_qty)}</span> : <span className="text-muted-foreground">0</span> },
  ];

  return (
    <div data-testid="customers-page" className="space-y-4">
      <PageHeader title="Customers" icon={<Building2 size={18} />} source={list.source}
        why="Who holds consigned stock in the field — hospitals, ambulatory surgery centres and distributors — with what is nettable, expiring or already expired at each, and the same customer across ERPs." />
      <Card bodyClassName="space-y-3" testId="customers-list">
        <div className="flex flex-wrap items-end gap-3">
          <label className="block min-w-[16rem] flex-1">
            <span className="mb-1 block text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Search customers</span>
            <span className="relative block"><Search size={14} className="pointer-events-none absolute left-2.5 top-2.5 text-muted-foreground" />
              <input type="search" name="q" value={text} onChange={(e) => setText(e.target.value)} placeholder="Name, key or global id (e.g. Northlake, GC-00001)" className={`${INPUT} pl-8`} data-testid="customer-search" /></span>
          </label>
          <label className="flex h-9 items-center gap-2 text-ui-sm">
            <input type="checkbox" name="include_internal" checked={includeInternal} onChange={(e) => set("include_internal", e.target.checked ? "true" : null)}
              className="h-4 w-4 accent-[hsl(var(--primary))]" data-testid="include-internal" />
            Include company-held (internal)
          </label>
        </div>
        {list.error && !d ? <ErrorState title="Customers could not load" error={list.error} onRetry={list.reload} />
          : !d ? <SkeletonCard lines={8} />
          : (
            <>
              <Pagination page={page} pageSize={size} total={d.total} onPage={setPage} onPageSize={(s) => { setSize(s); setPage(1); }} />
              <DataTable columns={columns} rows={d.rows} rowKey={(r) => r.customer_key} dense maxHeight="60vh" caption="Customers"
                initialSort={{ key: "on_hand_value_usd", dir: "desc" }} selectedKey={selected}
                onRowClick={(r) => set("customer", r.customer_key)}
                empty={<EmptyState title="No customers match" message={qText ? `Nothing matches “${qText}”. Try a shorter name or a global id.` : list.source?.detail || "No consignment customers on this date for these ERPs."} />} />
            </>
          )}
      </Card>
      <CustomerDrawer customerKey={selected} onClose={() => set("customer", null)} onOpen={(k) => set("customer", k)} />
    </div>
  );
}

function CustomerDrawer({ customerKey, onClose, onOpen }: { customerKey: string | null; onClose: () => void; onOpen: (k: string) => void }) {
  const { meta, date: picked } = useAppState();
  const q = useApi<CustomerDetailT>(customerKey ? withQuery(`/customers/${encodeURIComponent(customerKey)}`, { date: picked ?? undefined }) : null);
  const d = q.loading ? null : q.data;
  const c = d?.customer;
  const k = d?.kpis ?? {};
  const items = d?.items ?? [];
  const risky = items.filter((r) => (r.expired_qty ?? 0) > 0 || r.expiring_30d_qty > 0)
    .sort((a, b) => (b.expired_qty ?? 0) - (a.expired_qty ?? 0) || b.expiring_30d_qty - a.expiring_30d_qty);
  const itemCols: Column<FactRow>[] = [
    { key: "item_number", header: "Item", render: (r) => <span className="block max-w-[15rem]"><span className="block font-mono font-medium">{r.item_number ?? keyTail(r.item_key)}</span><span className="block truncate text-ui-2xs text-muted-foreground">{r.item_description}</span></span> },
    { key: "inventory_category", header: "Cat.", render: (r) => <span className="font-mono" title={CATEGORY_LABEL[r.inventory_category]}>{r.inventory_category}</span> },
    { key: "on_hand_qty", header: "On hand", align: "right", mono: true, render: (r) => qty(r.on_hand_qty, r.uom) },
    { key: "nettable_qty", header: "Nettable", align: "right", mono: true, render: (r) => qty(r.nettable_qty, r.uom) },
    { key: "on_hand_value_usd", header: "Value", format: "usd" },
  ];
  return (
    <SideDrawer open={!!customerKey} onClose={onClose} testId="customer-drawer" width={760}
      title={c?.customer_name ?? keyTail(customerKey)}
      subtitle={<span className="flex flex-wrap items-center gap-2">
        {c && <ErpBadge code={c.source_system} meta={meta} full />}
        <span className="font-mono">{customerKey}</span>
        {c?.customer_type && <StatusChip status={c.customer_type} />}
        {(c?.city || c?.country) && <span>· {[c.city, c.country].filter(Boolean).join(", ")}</span>}
      </span>}
      actions={<SourcePill source={q.source} />}>
      {q.error && !q.data ? <ErrorState compact title="This customer could not load" error={q.error} onRetry={q.reload} />
        : !d ? <SkeletonCard lines={8} />
        : !c ? <EmptyState compact title="Customer not found on this date" message={d.source?.detail} />
        : (
          <>
            <section className="grid grid-cols-2 gap-2 sm:grid-cols-4" data-testid="customer-kpis">
              {([["On hand", usd(k.on_hand_value_usd)], ["Nettable", usd(k.nettable_value_usd)], ["Expiring ≤ 30 d", qty(k.expiring_30d_qty)], ["Expired", qty(k.expired_qty)]] as const).map(([l, v]) => (
                <div key={l} className="rounded-lg border border-border/80 bg-background/40 px-3 py-2">
                  <div className="text-ui-2xs font-semibold uppercase tracking-wide text-muted-foreground">{l}</div>
                  <div className="num text-ui-lg font-medium">{v}</div>
                </div>
              ))}
            </section>
            {c.global_customer_id && (
              <section data-testid="siblings">
                <h3 className="mb-1 flex items-center gap-1.5 text-ui-sm font-bold"><Link2 size={14} className="text-primary" /> Same customer in other ERPs</h3>
                <p className="mb-2 text-ui-xs text-muted-foreground">
                  Governed cross-reference <span className="font-mono">{c.global_customer_id}</span>{c.global_customer_name ? ` · ${c.global_customer_name}` : ""} — customer numbers are only unique inside one ERP.
                </p>
                {d.siblings.length ? (
                  <ul className="grid gap-2 sm:grid-cols-2">
                    {d.siblings.map((s) => (
                      <li key={s.customer_key}>
                        <button type="button" onClick={() => onOpen(s.customer_key)} data-testid="sibling"
                          className="glass card-hover w-full rounded-lg px-3 py-2 text-left">
                          <span className="flex items-center justify-between gap-2"><ErpBadge code={s.source_system} meta={meta} full /><span className="num text-ui-sm font-medium">{usd(s.on_hand_value_usd)}</span></span>
                          <span className="mt-1 block truncate text-ui-sm font-medium">{s.customer_name ?? keyTail(s.customer_key)}</span>
                          <span className="block font-mono text-ui-2xs text-muted-foreground">{s.customer_key} · nettable {usd(s.nettable_value_usd)}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : <p className="text-ui-xs text-muted-foreground">Held in {erpName(c.source_system, meta)} only.</p>}
              </section>
            )}
            <section data-testid="expiry-risk">
              <h3 className="mb-2 text-ui-sm font-bold">Expiring and expired lots</h3>
              {risky.length ? (
                <ul className="space-y-1.5">
                  {risky.map((r) => (
                    <li key={`${r.item_key}-${r.inventory_category}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/70 px-3 py-1.5 text-ui-xs">
                      <span className="min-w-0"><span className="font-mono font-medium">{r.item_number ?? keyTail(r.item_key)}</span> <span className="text-muted-foreground">{r.item_description}</span></span>
                      <span className="flex gap-1.5">
                        {(r.expired_qty ?? 0) > 0 && <StatusChip status="EXPIRED" label={`expired ${qty(r.expired_qty, r.uom)}`} />}
                        {r.expiring_30d_qty > 0 && <StatusChip status="WARN" label={`≤30 d ${qty(r.expiring_30d_qty, r.uom)}`} />}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : <p className="text-ui-xs text-muted-foreground">No lots expired or expiring within 30 days at this customer.</p>}
            </section>
            <section>
              <div className="mb-2 flex items-center justify-between gap-2">
                <h3 className="text-ui-sm font-bold">Items held <span className="font-normal text-muted-foreground">· {num(items.length)}</span></h3>
                <Link to={withQuery("/snapshot", { customer: customerKey, source_system: c.source_system })} className="text-ui-xs font-semibold text-primary hover:underline">Open in Snapshot Explorer →</Link>
              </div>
              <DataTable columns={itemCols} rows={items} rowKey={(r) => `${r.item_key}|${r.inventory_category}`} dense maxHeight={360} testId="customer-items"
                initialSort={{ key: "on_hand_value_usd", dir: "desc" }} empty={<EmptyState compact title="No items held on this date" />} />
            </section>
            <p className="text-ui-2xs text-muted-foreground">Snapshot {date(items[0]?.snapshot_date ?? picked ?? meta?.latest_date)} · {humanize(c.customer_type)}</p>
          </>
        )}
    </SideDrawer>
  );
}

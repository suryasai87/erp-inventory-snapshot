import { Card } from "../../components";

const MEASURES: [string, string][] = [
  ["on_hand_qty", "Σ owned quantity in every stock status (WIP rows: quantity still in process)"],
  ["nettable_qty", "Σ quantity whose (ERP, holding type, stock status) is nettable under the rule version in force"],
  ["non_nettable_qty", "on_hand_qty − nettable_qty"],
  ["<status>_qty × 10", "one column per conformed stock status — they sum to on_hand_qty"],
  ["expiring_30d_qty", "nettable quantity in lots expiring within 30 days of the snapshot date"],
  ["*_value_usd", "quantity × standard unit cost (local) × FX on the snapshot date"],
];

/** The fact contract in one card (contracts/SNAPSHOT_FACT_DESIGN.md §2–3). */
export function FactContract() {
  return (
    <Card title="The fact contract" subtitle="erp_inv_gold.fact_inventory_snapshot_daily — a Kimball periodic snapshot, one partition per snapshot date" testId="fact-contract">
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3">
          <div>
            <div className="mb-1 text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Grain (primary key)</div>
            <code className="block rounded-lg border border-primary/35 bg-primary/8 px-3 py-2 font-mono text-ui-xs" data-testid="fact-grain">
              snapshot_date × source_system × customer_key × item_key × inventory_category
            </code>
            <p className="mt-1.5 text-ui-xs leading-relaxed text-muted-foreground">
              Item and customer numbers are unique only inside one ERP, so the ERP is part of the key; cross-ERP rollups use the governed
              <span className="font-mono"> global_item_id</span> / <span className="font-mono">global_customer_id</span>. Company-held stock resolves to
              <span className="font-mono"> &lt;ERP&gt;|INTERNAL</span>; consignment that cannot be resolved goes to <span className="font-mono">&lt;ERP&gt;|UNRESOLVED</span> (never dropped).
              Open work orders add a WIP row, so one item can hold FG and WIP rows on the same day.
            </p>
          </div>
          <div>
            <div className="mb-1 text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Nettable inventory</div>
            <p className="text-ui-xs leading-relaxed">
              Owned, usable stock the business counts as supply when netting demand (MRP-nettable). Decided by the governed rule
              <span className="font-mono"> (ERP, holding type, stock status) → is_nettable</span>, versioned. Rule version 1: only <b>Available</b> is nettable.
              A change applies from the next snapshot; every row records the <span className="font-mono">rule_version</span> it was computed with.
            </p>
          </div>
          <div className="rounded-lg border border-warning/40 bg-warning/8 px-3 py-2 text-ui-xs leading-relaxed" data-testid="semi-additive">
            <b className="text-warning">Semi-additive.</b> Quantities and values add across ERPs, customers, items and categories — <b>never across dates</b>.
            Every number in this app is for one snapshot date (the date picker), or a period-end / period-average.
          </div>
        </div>
        <div>
          <div className="mb-1 text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Measures (item's primary UOM · USD at the snapshot-date rate)</div>
          <dl className="divide-y divide-border/60 rounded-lg border border-border/70">
            {MEASURES.map(([k, v]) => (
              <div key={k} className="grid grid-cols-[10.5rem_1fr] gap-3 px-3 py-1.5 text-ui-xs">
                <dt className="font-mono font-medium">{k}</dt>
                <dd className="text-muted-foreground">{v}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-2 text-ui-2xs leading-relaxed text-muted-foreground">
            Carried on the row as of the snapshot (so history keeps its original classification): holding type, global ids, UOM, rule version,
            effective extract date and <span className="font-mono">is_carried_forward</span>. Vendor-owned consigned stock is excluded from on hand (reported in DQ).
          </p>
        </div>
      </div>
    </Card>
  );
}

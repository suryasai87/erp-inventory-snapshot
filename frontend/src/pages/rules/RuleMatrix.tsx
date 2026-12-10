import { Check, Clock, X } from "lucide-react";
import { ErpBadge, Tooltip } from "../../components";
import { useAppState } from "../../context/AppState";
import { HOLDING_LABEL } from "../../lib/erp";
import { dateTime } from "../../lib/format";
import type { Rule, RuleRequest, StockStatusMeta } from "../../lib/types";

export interface CellTarget { source_system: string; holding_type: string; stock_status: string; rule: Rule | null }

/** One ERP's rules: rows = stock statuses (precedence order), columns = holding types, cells = nettable ✓ / ✗. */
export function RuleMatrix({ erp, rules, pending, statuses, holdings, readOnly, onPropose }: {
  erp: string;
  rules: Rule[];
  pending: RuleRequest[];
  statuses: StockStatusMeta[];
  holdings: string[];
  readOnly: boolean;
  onPropose: (t: CellTarget) => void;
}) {
  const { meta } = useAppState();
  const at = (h: string, s: string) => rules.find((r) => r.source_system === erp && r.holding_type === h && r.stock_status === s) ?? null;
  const open = (h: string, s: string) => pending.find((r) => r.source_system === erp && r.holding_type === h && r.stock_status === s && r.status === "PENDING");
  const nettableCount = rules.filter((r) => r.source_system === erp && r.is_nettable).length;
  return (
    <section className="glass min-w-0 rounded-xl p-3" data-testid={`rule-matrix-${erp}`}>
      <div className="mb-2 flex items-center justify-between gap-2">
        <ErpBadge code={erp} meta={meta} full />
        <span className="font-mono text-ui-2xs text-muted-foreground">{nettableCount} nettable rule{nettableCount === 1 ? "" : "s"}</span>
      </div>
      <table className="w-full border-separate border-spacing-y-0.5 text-ui-xs" aria-label={`Nettable rules for ${erp}`}>
        <thead>
          <tr className="text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">
            <th scope="col" className="py-1 text-left">Stock status</th>
            {holdings.map((h) => <th key={h} scope="col" className="w-[6.5rem] py-1 text-center">{h === "CUSTOMER_CONSIGNMENT" ? "Consignment" : HOLDING_LABEL[h] ? "Internal" : h}</th>)}
          </tr>
        </thead>
        <tbody>
          {statuses.map((s) => (
            <tr key={s.stock_status}>
              <th scope="row" className="py-0.5 pr-2 text-left font-normal"><span className="font-medium">{s.label}</span></th>
              {holdings.map((h) => {
                const r = at(h, s.stock_status);
                const p = open(h, s.stock_status);
                const yes = r?.is_nettable === true;
                const label = `${erp} · ${HOLDING_LABEL[h] ?? h} · ${s.stock_status}: ${r ? (yes ? "nettable" : "not nettable") : "no rule"}${p ? " · change pending" : ""}`;
                return (
                  <td key={h} className="text-center">
                    <Tooltip width={280} className="w-full" content={
                      <span className="block space-y-1">
                        <span className="block font-semibold">{s.label} · {HOLDING_LABEL[h] ?? h}</span>
                        <span className="block">{r ? (yes ? "Nettable — counts as supply" : "Not nettable") : "No rule (treated as not nettable)"}</span>
                        {r?.rationale && <span className="block text-muted-foreground" data-testid="rule-rationale">{r.rationale}</span>}
                        {r && <span className="block font-mono text-ui-2xs text-muted-foreground">v{r.rule_version} · {r.updated_by} · {dateTime(r.updated_at)}</span>}
                        {p && <span className="block text-info">Pending: {p.proposed_is_nettable ? "make nettable" : "make not nettable"} (#{p.request_id})</span>}
                        {!readOnly && <span className="block text-primary">Click to propose a change</span>}
                      </span>
                    }>
                      <button type="button" disabled={readOnly} onClick={() => onPropose({ source_system: erp, holding_type: h, stock_status: s.stock_status, rule: r })}
                        aria-label={label} data-testid={`rule-cell-${erp}-${h}-${s.stock_status}`} data-nettable={r ? String(yes) : "none"}
                        className={`relative inline-flex h-7 w-full items-center justify-center gap-1 rounded-md border text-ui-2xs font-bold transition disabled:cursor-default
                          ${yes ? "border-success/45 bg-success/12 text-success" : r ? "border-border bg-muted/50 text-muted-foreground" : "border-dashed border-border text-muted-foreground"}
                          ${readOnly ? "" : "hover:border-primary/70 hover:shadow"}`}>
                        {yes ? <Check size={13} /> : <X size={13} />}{yes ? "nettable" : "no"}
                        {p && <Clock size={11} className="absolute right-1 top-1 text-info" aria-hidden />}
                      </button>
                    </Tooltip>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

import { CheckCircle2, Scale } from "lucide-react";
import { useState } from "react";
import { Banner, Card, EmptyState, ErrorState, PageHeader, SkeletonCard, StorePill } from "../../components";
import { useAppState } from "../../context/AppState";
import { useApi } from "../../hooks/useApi";
import { HOLDINGS, sourcesOf, statusesOf } from "../../lib/erp";
import type { RulesResponse, StockStatusMeta } from "../../lib/types";
import { VersionHistory } from "./History";
import { ProposeModal } from "./ProposeModal";
import { RefreshPanel } from "./RefreshPanel";
import { PendingRequests, RequestLog } from "./Requests";
import { CellTarget, RuleMatrix } from "./RuleMatrix";

export default function NettableRules() {
  const { meta, me, erps } = useAppState();
  const q = useApi<RulesResponse>("/rules");
  const [target, setTarget] = useState<CellTarget | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const d = q.data;
  const readOnly = d?.store !== "lakebase";
  const refresh = (note?: string) => { if (note) setNotice(note); q.reload(); setTick((t) => t + 1); };

  const statuses: StockStatusMeta[] = statusesOf(meta);
  for (const r of d?.rules ?? []) {
    if (!statuses.some((s) => s.stock_status === r.stock_status)) statuses.push({ stock_status: r.stock_status, precedence: 99, label: r.stock_status, fact_column: "" });
  }
  const holdings: string[] = meta?.holding_types?.length ? meta.holding_types : [...HOLDINGS];
  const erpList = sourcesOf(meta).map((s) => s.source_system).filter((e) => (!erps.length || erps.includes(e)));

  return (
    <div data-testid="rules-page" className="space-y-4">
      <PageHeader title="Nettable Rules" icon={<Scale size={18} />}
        pill={d ? <StorePill available={!readOnly} /> : null}
        why="Which stock counts as supply is a business decision, not code: one governed rule per ERP × holding type × stock status. Propose a change with a reason, see its exact impact, and an admin approves."
        actions={d && <span className="inline-flex items-center gap-1.5 rounded-full border border-primary/40 bg-primary/10 px-2.5 py-1 text-ui-xs font-bold text-primary" data-testid="rule-version-badge">rule version {d.rule_version}</span>} />

      <Banner title="Changes apply from the next snapshot; past snapshots are never re-stated." testId="rules-banner"
        actions={me?.is_admin && !readOnly ? <RefreshPanel /> : undefined}>
        Every fact row records the rule version it was computed with. An admin can rebuild the latest date now with the rules in force.
      </Banner>
      {d && readOnly && (
        <Banner tone="warning" title="The governed rule store is unavailable — rules are read-only" testId="store-unavailable">
          Showing the latest approved version from Unity Catalog (ref_nettable_rule). Proposals, approvals and re-snapshots resume when Lakebase is back.
        </Banner>
      )}
      {notice && (
        <div role="status" data-testid="rules-notice" className="flex items-center gap-2 rounded-xl border border-success/40 bg-success/10 px-4 py-2.5 text-ui-sm">
          <CheckCircle2 size={16} className="text-success" /> {notice}
          <button type="button" onClick={() => setNotice(null)} className="ml-auto text-ui-xs font-semibold text-muted-foreground hover:text-foreground">Dismiss</button>
        </div>
      )}

      {q.error && !d ? <ErrorState title="The rules could not load" error={q.error} onRetry={q.reload} />
        : !d ? <div className="grid gap-3 lg:grid-cols-2 2xl:grid-cols-3"><SkeletonCard lines={10} /><SkeletonCard lines={10} /><SkeletonCard lines={10} /></div>
        : (
          <>
            <Card title="Rule matrix" testId="rule-matrix-card"
              subtitle={readOnly ? "Rows: stock statuses in precedence order · columns: holding type. Hover a cell for its rationale." : "Rows: stock statuses in precedence order · columns: holding type. Hover a cell for its rationale; click it to propose a change."}>
              {d.rules.length === 0 ? <EmptyState compact title="No rules loaded" /> : (
                <div className="grid gap-3 lg:grid-cols-2 2xl:grid-cols-3">
                  {erpList.map((e) => (
                    <RuleMatrix key={e} erp={e} rules={d.rules} pending={d.pending} statuses={statuses} holdings={holdings} readOnly={readOnly} onPropose={setTarget} />
                  ))}
                </div>
              )}
            </Card>
            <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
              <Card title={`Pending requests · ${d.pending.length}`} subtitle="Each shows its exact impact on the latest snapshot. Approve / Reject need an admin and a comment." testId="pending-card">
                <PendingRequests pending={d.pending} readOnly={readOnly} onChanged={refresh} />
              </Card>
              <Card title="Version history" subtitle="Every approved version; v1 is the seeded default (only Available is nettable)." testId="history-card">
                <VersionHistory current={d.rule_version} tick={tick} />
              </Card>
            </div>
            <Card title="All requests" subtitle="Who proposed what, and how it was decided." testId="log-card">
              <RequestLog tick={tick} />
            </Card>
          </>
        )}
      <ProposeModal target={target} ruleVersion={d?.rule_version ?? 0} onClose={() => setTarget(null)} onCreated={() => refresh()} />
    </div>
  );
}

import { ArrowRight, CheckCircle2, RefreshCw, Undo2, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, ConfirmModal, EmptyState, ErpBadge, ErrorState, Segmented, SkeletonCard, StatusChip } from "../../components";
import { useAppState } from "../../context/AppState";
import { useApi } from "../../hooks/useApi";
import { apiGet, apiPost, withQuery, writeErrorText } from "../../lib/api";
import { HOLDING_LABEL, statusLabel } from "../../lib/erp";
import { dateTime } from "../../lib/format";
import type { Impact, RuleRequest } from "../../lib/types";
import { ImpactView, impactOf } from "./Impact";

type Decision = { kind: "approve" | "reject"; request: RuleRequest } | null;

function Proposal({ r }: { r: RuleRequest }) {
  const { meta } = useAppState();
  return (
    <span className="flex flex-wrap items-center gap-1.5 text-ui-sm">
      <ErpBadge code={r.source_system} meta={meta} />
      <span className="font-medium">{statusLabel(r.stock_status, meta)}</span>
      <span className="text-muted-foreground">· {HOLDING_LABEL[r.holding_type] ?? r.holding_type}</span>
      <span className="inline-flex items-center gap-1 font-mono text-ui-xs">
        <span className="text-muted-foreground">{r.current_is_nettable ? "nettable" : "not nettable"}</span><ArrowRight size={12} />
        <b className={r.proposed_is_nettable ? "text-success" : "text-destructive"}>{r.proposed_is_nettable ? "nettable" : "not nettable"}</b>
      </span>
    </span>
  );
}

/** Pending requests: impact, Approve / Reject (admins, comment required), Withdraw (requester). */
export function PendingRequests({ pending, readOnly, onChanged }: { pending: RuleRequest[]; readOnly: boolean; onChanged: (note?: string) => void }) {
  const { me } = useAppState();
  const [decision, setDecision] = useState<Decision>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rowError, setRowError] = useState<Record<number, string>>({});
  const [fresh, setFresh] = useState<Record<number, Impact>>({});
  const [previewing, setPreviewing] = useState<number | null>(null);
  const isAdmin = me?.is_admin === true;

  const decide = async (comment: string) => {
    if (!decision) return;
    setBusy(true);
    setError(null);
    try {
      const body = await apiPost<{ rule_version?: number }>(`/rules/requests/${decision.request.request_id}/${decision.kind}`, { comment });
      const v = body && typeof body === "object" ? body.rule_version : undefined;
      setDecision(null);
      onChanged(decision.kind === "approve"
        ? `Request #${decision.request.request_id} approved${v ? ` — rule version ${v}` : ""}. It applies from the next snapshot; past snapshots are never re-stated.`
        : `Request #${decision.request.request_id} rejected.`);
    } catch (e) {
      setError(writeErrorText(e));
      // a 409 means the request is no longer PENDING (e.g. STALE) — refresh the list behind the dialog
      if ((e as { status?: number }).status === 409) onChanged();
    } finally {
      setBusy(false);
    }
  };

  const withdraw = async (r: RuleRequest) => {
    setRowError((m) => ({ ...m, [r.request_id]: "" }));
    try {
      await apiPost(`/rules/requests/${r.request_id}/withdraw`);
      onChanged(`Request #${r.request_id} withdrawn.`);
    } catch (e) {
      setRowError((m) => ({ ...m, [r.request_id]: writeErrorText(e) }));
    }
  };

  const preview = async (r: RuleRequest) => {
    setPreviewing(r.request_id);
    setRowError((m) => ({ ...m, [r.request_id]: "" }));
    try {
      const body = await apiGet<{ impact: Impact }>(`/api/rules/requests/${r.request_id}/preview`);
      if (body?.impact) setFresh((m) => ({ ...m, [r.request_id]: body.impact }));
    } catch (e) {
      setRowError((m) => ({ ...m, [r.request_id]: writeErrorText(e) }));
    } finally {
      setPreviewing(null);
    }
  };

  if (!pending.length) return <EmptyState compact title="No pending requests" message={readOnly ? "The governed store is unavailable, so new requests cannot be made right now." : "Click a rule cell to propose a change."} />;
  return (
    <>
      <ul className="space-y-3" data-testid="pending-list">
        {pending.map((r) => {
          const mine = !!me?.email && me.email.toLowerCase() === r.requested_by?.toLowerCase();
          return (
            <li key={r.request_id} className="rounded-xl border border-border/80 bg-background/30 p-3" data-testid="pending-request">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-2"><span className="font-mono text-ui-xs text-muted-foreground">#{r.request_id}</span><StatusChip status={r.status} /><Proposal r={r} /></div>
                  <p className="text-ui-xs"><span className="text-muted-foreground">Reason:</span> {r.reason}</p>
                  <p className="font-mono text-ui-2xs text-muted-foreground">{r.requested_by} · {dateTime(r.requested_at)} · against v{r.base_rule_version}</p>
                </div>
                {!readOnly && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button size="sm" variant="ghost" icon={<RefreshCw size={13} className={previewing === r.request_id ? "animate-spin" : ""} />} onClick={() => void preview(r)} data-testid="request-preview">Re-preview</Button>
                    {mine && <Button size="sm" icon={<Undo2 size={13} />} onClick={() => void withdraw(r)} data-testid="request-withdraw">Withdraw</Button>}
                    {isAdmin && <Button size="sm" variant="danger" icon={<XCircle size={13} />} onClick={() => { setError(null); setDecision({ kind: "reject", request: r }); }} data-testid="request-reject">Reject</Button>}
                    {isAdmin && <Button size="sm" variant="primary" icon={<CheckCircle2 size={13} />} onClick={() => { setError(null); setDecision({ kind: "approve", request: r }); }} data-testid="request-approve">Approve</Button>}
                  </div>
                )}
              </div>
              <div className="mt-2"><ImpactView impact={fresh[r.request_id] ?? impactOf(r)} compact /></div>
              {rowError[r.request_id] && <p role="alert" className="mt-2 rounded-md border border-destructive/40 bg-destructive/10 px-2 py-1 text-ui-xs text-destructive" data-testid="request-error">{rowError[r.request_id]}</p>}
            </li>
          );
        })}
      </ul>
      {!isAdmin && !readOnly && <p className="mt-2 text-ui-2xs text-muted-foreground" data-testid="admin-only-note">Only app admins can approve or reject requests.</p>}
      <ConfirmModal open={!!decision} testId="decision-modal" submitting={busy} error={error}
        title={decision?.kind === "approve" ? `Approve request #${decision?.request.request_id}` : `Reject request #${decision?.request.request_id}`}
        subtitle={decision?.kind === "approve" ? "Bumps the rule version in one transaction; applies from the next snapshot." : "The rule stays as it is."}
        summary={decision ? <div className="space-y-2"><Proposal r={decision.request} /><ImpactView impact={fresh[decision.request.request_id] ?? impactOf(decision.request)} compact /></div> : null}
        reasonLabel="Comment (required)" minReason={1} placeholder="Why — recorded with the decision in the audit trail"
        confirmLabel={decision?.kind === "approve" ? "Approve" : "Reject"} tone={decision?.kind === "reject" ? "danger" : "primary"}
        onCancel={() => { setDecision(null); setError(null); }} onConfirm={decide} />
    </>
  );
}

const STATUSES = ["ALL", "PENDING", "APPROVED", "REJECTED", "STALE", "WITHDRAWN"] as const;

/** Every request, filterable by status (GET /api/rules/requests?status=). */
export function RequestLog({ tick }: { tick: number }) {
  const [status, setStatus] = useState<(typeof STATUSES)[number]>("ALL");
  const q = useApi<{ rows: RuleRequest[] }>(withQuery("/rules/requests", { status: status === "ALL" ? undefined : status }));
  const { reload } = q;
  useEffect(() => { if (tick) reload(); }, [tick, reload]);
  const rows = q.data?.rows ?? [];
  return (
    <div className="space-y-3" data-testid="request-log">
      <Segmented label="Request status" size="sm" value={status} onChange={setStatus} options={STATUSES.map((s) => ({ value: s, label: s === "ALL" ? "All" : s.charAt(0) + s.slice(1).toLowerCase() }))} />
      {q.error && !q.data ? <ErrorState compact title="Requests could not load" error={q.error} onRetry={q.reload} />
        : !q.data ? <SkeletonCard lines={4} />
        : rows.length === 0 ? <EmptyState compact title={status === "ALL" ? "No requests yet" : `No ${status.toLowerCase()} requests`} />
        : (
          <ul className="divide-y divide-border/60 rounded-lg border border-border/70">
            {rows.map((r) => (
              <li key={r.request_id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2" data-testid="log-row">
                <span className="flex min-w-0 flex-wrap items-center gap-2"><span className="font-mono text-ui-xs text-muted-foreground">#{r.request_id}</span><StatusChip status={r.status} /><Proposal r={r} /></span>
                <span className="font-mono text-ui-2xs text-muted-foreground">
                  {r.requested_by} · {dateTime(r.requested_at)}
                  {r.decided_by && <> · {r.status.toLowerCase()} by {r.decided_by}{r.decision_comment ? ` — “${r.decision_comment}”` : ""}</>}
                  {r.resulting_rule_version && <> · → v{r.resulting_rule_version}</>}
                </span>
              </li>
            ))}
          </ul>
        )}
    </div>
  );
}

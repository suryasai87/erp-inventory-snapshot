import { ArrowRight, GitPullRequestArrow, Loader2 } from "lucide-react";
import { FormEvent, useEffect, useId, useState } from "react";
import { Modal } from "../../components";
import { useAppState } from "../../context/AppState";
import { apiPost, writeErrorText } from "../../lib/api";
import { erpName, HOLDING_LABEL, statusLabel } from "../../lib/erp";
import type { RuleRequest } from "../../lib/types";
import { ImpactView, impactOf } from "./Impact";
import type { CellTarget } from "./RuleMatrix";

export const MIN_REASON = 10;

/** POST /api/rules/requests answers the request, either bare or as {request}; normalise. */
export function requestFrom(body: unknown): RuleRequest | null {
  if (!body || typeof body !== "object") return null;
  const b = body as { request?: RuleRequest; impact?: RuleRequest["impact"] } & Partial<RuleRequest>;
  const r = (b.request ?? (b.request_id !== undefined ? (b as RuleRequest) : null));
  if (!r) return null;
  return { ...r, impact: r.impact ?? b.impact ?? r.impact_json ?? null };
}

/** Propose flipping one rule: reason (≥ 10 chars) → the created request with its exact impact preview. */
export function ProposeModal({ target, ruleVersion, onClose, onCreated }: {
  target: CellTarget | null;
  ruleVersion: number;
  onClose: () => void;
  onCreated: (r: RuleRequest) => void;
}) {
  const { meta } = useAppState();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<RuleRequest | null>(null);
  const id = useId();
  useEffect(() => { if (target) { setReason(""); setError(null); setCreated(null); setBusy(false); } }, [target]);
  if (!target) return <Modal open={false} title="" onClose={onClose}>{null}</Modal>;
  const current = target.rule?.is_nettable === true;
  const proposed = !current;
  const ok = reason.trim().length >= MIN_REASON;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ok || busy) return;
    setBusy(true);
    setError(null);
    try {
      const body = await apiPost<unknown>("/rules/requests", {
        source_system: target.source_system, holding_type: target.holding_type, stock_status: target.stock_status,
        proposed_is_nettable: proposed, reason: reason.trim(),
      });
      const r = requestFrom(body);
      setCreated(r);
      if (r) onCreated(r);
    } catch (err) {
      setError(writeErrorText(err));
    } finally {
      setBusy(false);
    }
  };

  const Change = (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-background/40 p-3 text-ui-sm" data-testid="propose-change">
      <span className="font-semibold">{erpName(target.source_system, meta)}</span>
      <span className="text-muted-foreground">· {HOLDING_LABEL[target.holding_type] ?? target.holding_type} · {statusLabel(target.stock_status, meta)}</span>
      <span className="ml-auto inline-flex items-center gap-2 font-mono text-ui-xs">
        <span className={current ? "text-success" : "text-muted-foreground"}>{current ? "nettable" : "not nettable"}</span>
        <ArrowRight size={13} />
        <span className={proposed ? "font-bold text-success" : "font-bold text-destructive"}>{proposed ? "nettable" : "not nettable"}</span>
      </span>
    </div>
  );

  return (
    <Modal open title={created ? `Request #${created.request_id} submitted` : "Propose a nettable-rule change"} icon={<GitPullRequestArrow size={18} />}
      subtitle={created ? "An admin approves or rejects it. Nothing changes until then." : `Against rule version ${ruleVersion}. An admin approves; the change applies from the next snapshot.`}
      onClose={onClose} busy={busy} testId="propose-modal" width={620}>
      {created ? (
        <div className="space-y-3" data-testid="propose-result">
          {Change}
          <h3 className="text-ui-sm font-bold">Impact preview</h3>
          <ImpactView impact={impactOf(created)} />
          <div className="flex justify-end"><button type="button" onClick={onClose} data-autofocus className="rounded-lg bg-primary px-4 py-2 text-ui-sm font-bold text-primary-foreground">Done</button></div>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-3">
          {Change}
          {target.rule?.rationale && <p className="text-ui-xs text-muted-foreground">Current rationale: {target.rule.rationale}</p>}
          <div>
            <label htmlFor={id} className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">Reason (required, at least {MIN_REASON} characters)</label>
            <textarea id={id} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} required data-testid="propose-reason"
              placeholder="Why the business should count (or stop counting) this stock as supply — recorded in the audit trail"
              className="w-full resize-y rounded-lg border border-input bg-background/60 px-3 py-2 text-ui-sm outline-none focus:border-ring" />
            <div className="text-right font-mono text-ui-2xs text-muted-foreground" aria-live="polite">{ok ? " " : `${MIN_REASON - reason.trim().length} more character${MIN_REASON - reason.trim().length === 1 ? "" : "s"}`}</div>
          </div>
          {error && <div role="alert" data-testid="propose-error" className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-ui-sm text-destructive">{error}</div>}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onClose} disabled={busy} className="rounded-lg border border-border px-4 py-2 text-ui-sm font-semibold hover:bg-accent">Cancel</button>
            <button type="submit" disabled={!ok || busy} data-testid="propose-submit" className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-ui-sm font-bold text-primary-foreground disabled:opacity-45">
              {busy && <Loader2 size={15} className="animate-spin" />} Submit and preview impact
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}

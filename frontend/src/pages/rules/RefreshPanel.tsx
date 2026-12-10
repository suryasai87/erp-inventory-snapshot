import { ExternalLink, RefreshCcw } from "lucide-react";
import { useState } from "react";
import { Button, ConfirmModal } from "../../components";
import { useAppState } from "../../context/AppState";
import { apiPost, writeErrorText } from "../../lib/api";
import { date } from "../../lib/format";

/** Admin-only: re-snapshot the latest date now with the current rules (POST /api/admin/refresh, reason required). */
export function RefreshPanel() {
  const { meta } = useAppState();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [run, setRun] = useState<{ run_id: string | number; run_url: string | null } | null>(null);
  const latest = meta?.latest_date ?? null;
  const go = async (reason: string) => {
    setBusy(true);
    setError(null);
    try {
      const body = await apiPost<{ run_id: string | number; run_url: string | null }>("/admin/refresh", { ...(latest ? { snapshot_date: latest } : {}), reason });
      setRun(body);
      setOpen(false);
    } catch (e) {
      setError(writeErrorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="refresh-panel">
      <Button size="sm" variant="cta" icon={<RefreshCcw size={13} />} onClick={() => { setError(null); setOpen(true); }} data-testid="refresh-open">Re-snapshot latest date now</Button>
      {run && (
        <span className="inline-flex items-center gap-1.5 text-ui-xs" data-testid="refresh-run" role="status">
          Daily job run <span className="font-mono">{run.run_id}</span> started
          {run.run_url && <a href={run.run_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-semibold text-primary hover:underline">open run <ExternalLink size={11} /></a>}
        </span>
      )}
      <ConfirmModal open={open} testId="refresh-modal" submitting={busy} error={error}
        title="Re-snapshot the latest date" icon={<RefreshCcw size={18} />}
        subtitle={`Runs the daily job for ${latest ? date(latest) : "the latest date"} without landing new extracts, so the snapshot is rebuilt with the rules in force now.`}
        summary="Only that date is replaced (idempotent). Earlier snapshots keep the rule version they were computed with."
        minReason={10} confirmLabel="Start the re-snapshot" onCancel={() => setOpen(false)} onConfirm={go} />
    </div>
  );
}

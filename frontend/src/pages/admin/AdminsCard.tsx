import { Lock, ShieldPlus, UserMinus } from "lucide-react";
import { FormEvent, useState } from "react";
import { Button, Card, ConfirmModal, EmptyState, ErrorState, SkeletonCard, StatusChip } from "../../components";
import { useAppState } from "../../context/AppState";
import { useApi } from "../../hooks/useApi";
import { apiDelete, apiPost, writeErrorText } from "../../lib/api";
import { dateTime } from "../../lib/format";
import type { AdminEntry } from "../../lib/types";
import { EMAIL_RE, UserCombobox } from "./UserCombobox";

const MIN_REASON = 5;

function lockReason(a: AdminEntry, count: number): string {
  if (a.source === "deployer") return "The deployer is always an admin";
  if (a.source === "bootstrap") return "Bootstrap admin from the deployment configuration";
  if (count <= 1) return "The last admin cannot be removed";
  return "Not removable";
}

/** App admins: list with source, grant (any email, reason required), revoke with reason. */
export function AdminsCard({ onChanged }: { onChanged: () => void }) {
  const { me } = useAppState();
  const q = useApi<{ admins: AdminEntry[] }>("/admin/admins");
  const [email, setEmail] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [revoke, setRevoke] = useState<AdminEntry | null>(null);
  const [revokeBusy, setRevokeBusy] = useState(false);
  const [revokeError, setRevokeError] = useState<string | null>(null);
  const admins = q.data?.admins ?? [];
  const ok = EMAIL_RE.test(email.trim()) && reason.trim().length >= MIN_REASON;

  const grant = async (e: FormEvent) => {
    e.preventDefault();
    if (!ok || busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiPost("/admin/admins", { email: email.trim(), reason: reason.trim() });
      setNotice(`${email.trim()} is now an app admin.`);
      setEmail("");
      setReason("");
      q.reload();
      onChanged();
    } catch (err) {
      setError(writeErrorText(err));
    } finally {
      setBusy(false);
    }
  };

  const doRevoke = async (r: string) => {
    if (!revoke) return;
    setRevokeBusy(true);
    setRevokeError(null);
    try {
      await apiDelete(`/admin/admins/${encodeURIComponent(revoke.email)}`, { reason: r });
      setNotice(`${revoke.email} is no longer an app admin.`);
      setRevoke(null);
      q.reload();
      onChanged();
    } catch (err) {
      setRevokeError(writeErrorText(err));
    } finally {
      setRevokeBusy(false);
    }
  };

  return (
    <Card title="App admins" subtitle="Admins approve nettable-rule changes and manage access. The deployer is an admin automatically; grant anyone else here with a reason." testId="admins-card">
      <div className="space-y-4">
        {q.error && !q.data ? <ErrorState compact title="Admins could not load" error={q.error} onRetry={q.reload} />
          : !q.data ? <SkeletonCard lines={4} />
          : admins.length === 0 ? <EmptyState compact title="No admins recorded" />
          : (
            <ul className="divide-y divide-border/60 rounded-lg border border-border/70" data-testid="admins-list">
              {admins.map((a) => (
                <li key={a.email} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2" data-testid="admin-row">
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-2"><span className="font-medium">{a.email}</span><StatusChip status={a.source} />{me?.email?.toLowerCase() === a.email.toLowerCase() && <span className="text-ui-2xs text-muted-foreground">(you)</span>}</span>
                    <span className="block font-mono text-ui-2xs text-muted-foreground">{a.granted_by ? `granted by ${a.granted_by} · ` : ""}{dateTime(a.granted_at)}{a.reason ? ` · “${a.reason}”` : ""}</span>
                  </span>
                  {a.removable
                    ? <Button size="sm" variant="ghost" icon={<UserMinus size={13} />} onClick={() => { setRevokeError(null); setRevoke(a); }} data-testid="admin-revoke">Revoke</Button>
                    : <span className="inline-flex items-center gap-1 text-ui-2xs text-muted-foreground" title={lockReason(a, admins.length)} data-testid="admin-locked"><Lock size={12} /> {lockReason(a, admins.length)}</span>}
                </li>
              ))}
            </ul>
          )}
        <form onSubmit={grant} className="grid gap-3 rounded-lg border border-dashed border-border p-3 md:grid-cols-[1fr_1fr_auto] md:items-end" data-testid="grant-form">
          <UserCombobox value={email} onChange={setEmail} />
          <label className="block">
            <span className="mb-1 block text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">Reason (required)</span>
            <input name="reason" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why they need admin — audited" data-testid="grant-reason"
              className="h-9 w-full rounded-lg border border-input bg-background/60 px-2.5 text-ui-sm outline-none focus:border-ring" />
          </label>
          <Button type="submit" variant="primary" disabled={!ok || busy} icon={<ShieldPlus size={14} />} data-testid="grant-submit">Grant admin</Button>
        </form>
        {error && <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-1.5 text-ui-sm text-destructive" data-testid="grant-error">{error}</p>}
        {notice && <p role="status" className="text-ui-sm text-success" data-testid="admin-notice">{notice}</p>}
      </div>
      <ConfirmModal open={!!revoke} testId="revoke-modal" submitting={revokeBusy} error={revokeError} tone="danger"
        title={`Revoke admin from ${revoke?.email ?? ""}`} subtitle="They keep using the app; they can no longer approve rules or manage admins."
        minReason={MIN_REASON} confirmLabel="Revoke admin" onCancel={() => setRevoke(null)} onConfirm={doRevoke} />
    </Card>
  );
}

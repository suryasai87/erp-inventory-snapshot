import { AnimatePresence, motion } from "framer-motion";
import { Loader2, X } from "lucide-react";
import { FormEvent, ReactNode, useEffect, useId, useRef, useState } from "react";

/** Dialog shell: backdrop + Escape close (unless busy), focus moves into the dialog and back to the opener. */
export function Modal({ open, title, subtitle, icon, onClose, busy = false, children, width = 560, testId = "modal" }: {
  open: boolean;
  title: ReactNode;
  subtitle?: ReactNode;
  icon?: ReactNode;
  onClose: () => void;
  busy?: boolean;
  children: ReactNode;
  width?: number;
  testId?: string;
}) {
  const titleId = useId();
  const panel = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!open) return;
    const opener = document.activeElement as HTMLElement | null;
    const t = setTimeout(() => {
      const first = panel.current?.querySelector<HTMLElement>("textarea, input, select, button[data-autofocus]");
      (first ?? panel.current)?.focus();
    }, 30);
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => { clearTimeout(t); window.removeEventListener("keydown", onKey); opener?.focus?.(); };
  }, [open, busy, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-[900] grid place-items-center bg-black/55 p-4 backdrop-blur-sm"
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
          onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
          <motion.div ref={panel} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} data-testid={testId}
            initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 8 }}
            transition={{ type: "spring", stiffness: 260, damping: 26 }}
            style={{ maxWidth: width }}
            className="max-h-[90vh] w-full overflow-y-auto rounded-2xl border border-border bg-popover p-5 text-popover-foreground shadow-2xl outline-none">
            <div className="mb-3 flex items-start justify-between gap-3">
              <div className="flex min-w-0 items-center gap-2.5">
                {icon && <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-primary/15 text-primary">{icon}</span>}
                <div className="min-w-0">
                  <h2 id={titleId} className="text-ui-lg font-bold leading-tight">{title}</h2>
                  {subtitle && <div className="mt-0.5 text-ui-xs text-muted-foreground">{subtitle}</div>}
                </div>
              </div>
              <button type="button" onClick={onClose} disabled={busy} aria-label="Close" className="rounded p-1 text-muted-foreground hover:bg-accent hover:text-foreground"><X size={16} /></button>
            </div>
            {children}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

/**
 * Confirm a governed action with a required reason / comment (recorded in the audit trail). The server re-checks
 * everything (role, state, version); this dialog only collects intent and shows the server's error inline.
 */
export function ConfirmModal({ open, title, subtitle, icon, summary, reasonLabel = "Reason (required)", minReason = 1, placeholder,
  confirmLabel, tone = "primary", onCancel, onConfirm, submitting = false, error = null, testId = "confirm-modal", children }: {
  open: boolean;
  title: ReactNode;
  subtitle?: ReactNode;
  icon?: ReactNode;
  summary?: ReactNode;
  reasonLabel?: string;
  /** Minimum characters of the reason (0 = no reason field). */
  minReason?: number;
  placeholder?: string;
  confirmLabel: string;
  tone?: "primary" | "danger";
  onCancel: () => void;
  onConfirm: (reason: string) => void | Promise<void>;
  submitting?: boolean;
  error?: string | null;
  testId?: string;
  children?: ReactNode;
}) {
  const [reason, setReason] = useState("");
  const id = useId();
  useEffect(() => { if (open) setReason(""); }, [open]);
  const ok = minReason === 0 || reason.trim().length >= minReason;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!ok || submitting) return;
    void onConfirm(reason.trim());
  };
  return (
    <Modal open={open} title={title} subtitle={subtitle} icon={icon} onClose={onCancel} busy={submitting} testId={testId}>
      <form onSubmit={submit}>
        {summary && <div className="mb-3 rounded-lg border border-border bg-background/40 p-3 text-ui-sm">{summary}</div>}
        {children}
        {minReason > 0 && (
          <>
            <label htmlFor={id} className="mb-1 block text-ui-xs font-semibold uppercase tracking-wide text-muted-foreground">{reasonLabel}</label>
            <textarea id={id} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} required
              placeholder={placeholder ?? (minReason > 1 ? `At least ${minReason} characters — recorded in the audit trail` : "Recorded in the audit trail")}
              className="mb-1 w-full resize-y rounded-lg border border-input bg-background/60 px-3 py-2 text-ui-sm outline-none focus:border-ring" />
            <div className="mb-3 text-right font-mono text-ui-2xs text-muted-foreground" aria-live="polite">
              {minReason > 1 && reason.trim().length < minReason ? `${minReason - reason.trim().length} more character${minReason - reason.trim().length === 1 ? "" : "s"}` : " "}
            </div>
          </>
        )}
        {error && <div role="alert" data-testid={`${testId}-error`} className="mb-3 rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-ui-sm text-destructive">{error}</div>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onCancel} disabled={submitting} className="rounded-lg border border-border px-4 py-2 text-ui-sm font-semibold hover:bg-accent">Cancel</button>
          <button type="submit" disabled={!ok || submitting} data-testid={`${testId}-submit`}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-ui-sm font-bold disabled:opacity-45 ${tone === "danger" ? "bg-destructive text-destructive-foreground" : "bg-primary text-primary-foreground"}`}>
            {submitting && <Loader2 size={15} className="animate-spin" />}
            {confirmLabel}
          </button>
        </div>
      </form>
    </Modal>
  );
}

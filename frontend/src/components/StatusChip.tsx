export type Tone = "success" | "warning" | "danger" | "info" | "neutral" | "primary" | "violet";

const TONE: Record<Tone, string> = {
  success: "bg-success/12 text-success border-success/35",
  warning: "bg-warning/12 text-warning border-warning/40",
  danger: "bg-destructive/12 text-destructive border-destructive/40",
  info: "bg-info/12 text-info border-info/35",
  neutral: "bg-muted text-muted-foreground border-border",
  primary: "bg-primary/12 text-primary border-primary/40",
  violet: "bg-violet/14 text-violet border-violet/40",
};

// Statuses used across the load audit, DQ checks, rule requests and job runs → tone.
const AUTO: Record<string, Tone> = {
  OK: "success", PASS: "success", APPROVED: "success", SUCCESS: "success", TERMINATED_SUCCESS: "success", RUNNING: "info",
  PENDING: "info", QUEUED: "info", INFO: "info", CARRIED_FORWARD: "warning", WARN: "warning", STALE: "warning",
  MISSING: "danger", FAIL: "danger", FAILED: "danger", REJECTED: "danger", ERROR: "danger", CANCELED: "neutral", CANCELLED: "neutral",
  WITHDRAWN: "neutral", TERMINATED: "neutral", SKIPPED: "neutral",
  DEPLOYER: "primary", BOOTSTRAP: "violet", GRANTED: "info",
  AVAILABLE: "success", EXPIRED: "danger", BLOCKED: "danger", HOLD: "warning", QUALITY_INSPECTION: "warning", RESTRICTED: "warning",
  RETURNS: "warning", IN_TRANSIT: "info", NON_NETTABLE_LOCATION: "warning", WIP_IN_PROCESS: "violet",
};

/** Small status chip; tone auto-derived from the app's statuses (OK / CARRIED_FORWARD / MISSING, PASS / WARN / FAIL, …). */
export function StatusChip({ status, tone, label, className = "", title }: { status: string | null | undefined; tone?: Tone; label?: string; className?: string; title?: string }) {
  if (!status) return <span className="text-muted-foreground">—</span>;
  const t = tone ?? AUTO[status.toUpperCase()] ?? "neutral";
  return (
    <span data-testid="status-chip" data-tone={t} title={title}
      className={`inline-flex items-center whitespace-nowrap rounded-full border px-2 py-px text-ui-2xs font-bold uppercase tracking-wide ${TONE[t]} ${className}`}>
      {label ?? status.replace(/_/g, " ")}
    </span>
  );
}

import { ExternalLink } from "lucide-react";
import { useEffect } from "react";
import { Card, Column, DataTable, EmptyState, ErrorState, SkeletonCard, StatusChip } from "../../components";
import { useApi } from "../../hooks/useApi";
import { withQuery } from "../../lib/api";
import { date, dateTime } from "../../lib/format";
import type { AuditEvent, JobRun } from "../../lib/types";

/** Last 10 runs of the daily snapshot job (GET /api/admin/runs). */
export function RunsCard() {
  const q = useApi<{ runs: JobRun[] }>("/admin/runs");
  const cols: Column<JobRun>[] = [
    { key: "run_id", header: "Run", render: (r) => r.run_url
      ? <a href={r.run_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-primary hover:underline">{r.run_id}<ExternalLink size={11} /></a>
      : <span className="font-mono">{r.run_id}</span> },
    { key: "snapshot_date", header: "Snapshot date", render: (r) => (r.snapshot_date ? date(r.snapshot_date) : "today (UTC)") },
    { key: "state", header: "State", render: (r) => <StatusChip status={r.state} /> },
    { key: "result", header: "Result", render: (r) => <StatusChip status={r.result} /> },
    { key: "start_time", header: "Started", render: (r) => dateTime(r.start_time), sortValue: (r) => (typeof r.start_time === "number" ? r.start_time : r.start_time ? Date.parse(r.start_time) : null) },
    { key: "end_time", header: "Ended", render: (r) => dateTime(r.end_time) },
  ];
  return (
    <Card title="Daily job — recent runs" subtitle="land → rules_sync → conform → snapshot → DQ → serve. Links open the run in the workspace (your own permissions)." testId="runs-card">
      {q.error && !q.data ? <ErrorState compact title="Runs could not load" error={q.error} onRetry={q.reload} />
        : !q.data ? <SkeletonCard lines={4} />
        : <DataTable columns={cols} rows={q.data.runs} rowKey={(r) => String(r.run_id)} dense testId="runs-table" initialSort={{ key: "start_time", dir: "desc" }}
            empty={<EmptyState compact title="No runs yet" message="The daily job has not run in this workspace." />} />}
    </Card>
  );
}

const detailText = (d: unknown): string => {
  if (d === null || d === undefined) return "";
  if (typeof d === "string") return d;
  try { return JSON.stringify(d); } catch { return String(d); }
};

/** Audit trail (GET /api/admin/audit). */
export function AuditCard({ tick }: { tick: number }) {
  const q = useApi<{ rows: AuditEvent[] }>(withQuery("/admin/audit", { limit: 200 }));
  const { reload } = q;
  useEffect(() => { if (tick) reload(); }, [tick, reload]);
  const cols: Column<AuditEvent>[] = [
    { key: "event_ts", header: "When", render: (r) => <span className="whitespace-nowrap font-mono text-ui-xs">{dateTime(r.event_ts)}</span> },
    { key: "actor", header: "Actor", render: (r) => <span className="text-ui-xs">{r.actor}</span> },
    { key: "action", header: "Action", render: (r) => <span className="rounded bg-muted px-1.5 py-px font-mono text-ui-2xs">{r.action}</span> },
    { key: "target", header: "Target", render: (r) => <span className="font-mono text-ui-xs">{r.target ?? "—"}</span> },
    { key: "detail", header: "Detail", sortable: false, render: (r) => <span className="block max-w-[32rem] truncate font-mono text-ui-2xs text-muted-foreground" title={detailText(r.detail)}>{detailText(r.detail) || "—"}</span> },
  ];
  return (
    <Card title="Audit trail" subtitle="Every rule request, decision, admin grant / revoke and re-snapshot, newest first." testId="audit-log-card">
      {q.error && !q.data ? <ErrorState compact title="The audit trail could not load" error={q.error} onRetry={q.reload} />
        : !q.data ? <SkeletonCard lines={6} />
        : <DataTable columns={cols} rows={q.data.rows} rowKey={(r) => String(r.event_id)} dense maxHeight="50vh" testId="audit-table" initialSort={{ key: "event_ts", dir: "desc" }}
            empty={<EmptyState compact title="No audited actions yet" />} />}
    </Card>
  );
}

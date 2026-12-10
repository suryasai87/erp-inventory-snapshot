import { Scale, ShieldCheck } from "lucide-react";
import { useMemo } from "react";
import { Card, Column, DataTable, EmptyState, ErpBadge, ErrorState, GridCell, PageHeader, SkeletonCard, StatusChip, StatusGrid } from "../../components";
import { useAppState, useWindow } from "../../context/AppState";
import { useApi } from "../../hooks/useApi";
import { withQuery, worstSource } from "../../lib/api";
import { erpName, erpShort, sourcesOf } from "../../lib/erp";
import { date, humanize, num, qty, shortDate } from "../../lib/format";
import type { AuditRow, DqCheck, DqChecks, Source } from "../../lib/types";

const RECON = ["bronze_fact_reconciliation", "wip_reconciliation"];
const ORDER: Record<string, number> = { FAIL: 0, WARN: 1, PASS: 2 };

export default function DataQuality() {
  const { meta, date: picked, setDate, effectiveDate, erps } = useAppState();
  const win = useWindow(90);
  const audit = useApi<{ rows: AuditRow[]; source: Source }>(withQuery("/dq/audit", { from: win.from, to: win.to }));
  const checks = useApi<DqChecks>(withQuery("/dq/checks", { date: picked ?? undefined }));
  const inErp = (s: string) => !erps.length || erps.includes(s);

  const auditRows = useMemo(() => (audit.data?.rows ?? []).filter((r) => inErp(r.source_system)), [audit.data, erps]); // eslint-disable-line react-hooks/exhaustive-deps
  const checkRows = useMemo(() => (checks.data?.rows ?? []).filter((r) => inErp(r.source_system))
    .sort((a, b) => (ORDER[a.status] ?? 3) - (ORDER[b.status] ?? 3) || a.check_name.localeCompare(b.check_name) || a.source_system.localeCompare(b.source_system)), [checks.data, erps]); // eslint-disable-line react-hooks/exhaustive-deps
  const summary = erps.length
    ? { pass: checkRows.filter((r) => r.status === "PASS").length, warn: checkRows.filter((r) => r.status === "WARN").length, fail: checkRows.filter((r) => r.status === "FAIL").length }
    : checks.data?.summary ?? { pass: 0, warn: 0, fail: 0 };
  const order = sourcesOf(meta).map((s) => s.source_system).filter(inErp);
  const cells: GridCell[] = auditRows.map((r) => ({
    x: r.snapshot_date, y: r.source_system, status: r.status,
    title: `${date(r.snapshot_date)} · ${erpName(r.source_system, meta)}: ${humanize(r.status)} · effective extract ${r.effective_extract_date ? date(r.effective_extract_date) : "none"} · ${num(r.fact_rows)} fact rows · ${num(r.bronze_rows)} bronze rows`,
  }));
  const counts = { OK: 0, CARRIED_FORWARD: 0, MISSING: 0 } as Record<string, number>;
  for (const r of auditRows) counts[r.status] = (counts[r.status] ?? 0) + 1;
  const exceptions = auditRows.filter((r) => r.status !== "OK").sort((a, b) => b.snapshot_date.localeCompare(a.snapshot_date));
  const recon = checkRows.filter((r) => RECON.includes(r.check_name));
  const checkDate = checks.data?.date ?? effectiveDate;

  const columns: Column<DqCheck>[] = [
    { key: "source_system", header: "ERP", render: (r) => <ErpBadge code={r.source_system} meta={meta} /> },
    { key: "check_name", header: "Check", render: (r) => <span className="font-mono text-ui-xs">{r.check_name}</span> },
    { key: "severity", header: "Severity", render: (r) => <span className="font-mono text-ui-2xs text-muted-foreground">{r.severity}</span> },
    { key: "status", header: "Result", render: (r) => <StatusChip status={r.status} />, sortValue: (r) => ORDER[r.status] ?? 3 },
    { key: "observed_value", header: "Observed", format: "qty" },
    { key: "expected_value", header: "Expected", format: "qty" },
    { key: "detail", header: "Detail", sortable: false, render: (r) => <span className="block max-w-[28rem] text-ui-xs text-muted-foreground">{r.detail || "—"}</span> },
  ];

  return (
    <div data-testid="quality-page" className="space-y-4">
      <PageHeader title="Data Quality" icon={<ShieldCheck size={18} />} source={worstSource(audit.source, checks.source)}
        why="Did every ERP feed the day, and does the fact reconcile to what the ERP says? A load audit per date × ERP and the checks that must hold before anyone trusts a number." />

      <Card title="Load audit · 90 days" testId="audit-card"
        subtitle="One cell per snapshot date × ERP: green = fresh extract, amber = carried forward (≤ 3 days), red = missing. Click a cell to check that date."
        actions={<span className="flex flex-wrap gap-1.5 text-ui-2xs" data-testid="audit-counts">
          <StatusChip status="OK" label={`${counts.OK ?? 0} ok`} /><StatusChip status="CARRIED_FORWARD" label={`${counts.CARRIED_FORWARD ?? 0} carried forward`} /><StatusChip status="MISSING" label={`${counts.MISSING ?? 0} missing`} />
        </span>}>
        {audit.error && !audit.data ? <ErrorState compact title="The load audit could not load" error={audit.error} onRetry={audit.reload} />
          : !audit.data ? <SkeletonCard lines={6} />
          : cells.length === 0 ? <EmptyState compact title="No load audit in this window" message={audit.source?.detail || "Nothing was loaded for these dates."} />
          : (
            <>
              <StatusGrid cells={cells} yOrder={order} yLabel={(y) => erpShort(y)} selectedX={checkDate} onCellClick={(c) => setDate(c.x)} />
              {exceptions.length > 0 && (
                <ul className="mt-3 flex flex-wrap gap-2" data-testid="audit-exceptions">
                  {exceptions.slice(0, 12).map((r) => (
                    <li key={`${r.snapshot_date}-${r.source_system}`}>
                      <button type="button" onClick={() => setDate(r.snapshot_date)} className="inline-flex items-center gap-1.5 rounded-lg border border-border/80 bg-background/40 px-2 py-1 text-ui-xs hover:border-primary/50">
                        <StatusChip status={r.status} /> <span className="font-semibold">{erpShort(r.source_system)}</span>
                        <span className="font-mono text-muted-foreground">{shortDate(r.snapshot_date)} ← extract {r.effective_extract_date ? shortDate(r.effective_extract_date) : "none"}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
      </Card>

      <Card title={`Checks · ${date(checkDate)}`} testId="checks-card"
        subtitle="Every check per ERP for the selected snapshot date (FAIL first). Reconciliation compares source-native bronze totals with the fact and must be exactly 0."
        actions={<span className="flex gap-1.5" data-testid="checks-summary">
          <StatusChip status="PASS" label={`${summary.pass} pass`} /><StatusChip status="WARN" label={`${summary.warn} warn`} /><StatusChip status="FAIL" label={`${summary.fail} fail`} />
        </span>}>
        {checks.error && !checks.data ? <ErrorState compact title="The DQ checks could not load" error={checks.error} onRetry={checks.reload} />
          : !checks.data ? <SkeletonCard lines={6} />
          : (
            <div className="space-y-4">
              {recon.length > 0 && (
                <section data-testid="reconciliation" className="rounded-xl border border-primary/30 bg-primary/5 p-3">
                  <h3 className="mb-2 flex items-center gap-1.5 text-ui-sm font-bold"><Scale size={14} className="text-primary" /> Reconciliation — bronze vs fact</h3>
                  <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                    {recon.map((r) => {
                      const diff = r.observed_value !== null && r.expected_value !== null ? r.observed_value - r.expected_value : null;
                      return (
                        <div key={`${r.source_system}-${r.check_name}`} data-testid="recon-item" data-status={r.status}
                          className={`rounded-lg border px-3 py-2 ${r.status === "PASS" ? "border-success/35 bg-success/5" : "border-destructive/45 bg-destructive/8"}`}>
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-ui-xs font-semibold">{erpName(r.source_system, meta)}</span><StatusChip status={r.status} />
                          </div>
                          <div className="font-mono text-ui-2xs text-muted-foreground">{r.check_name === "wip_reconciliation" ? "open orders vs WIP in process" : "source on hand vs fact on hand"}</div>
                          <div className="num mt-1 text-ui-xs">{qty(r.observed_value)} vs {qty(r.expected_value)} · <b className={diff === 0 ? "text-success" : "text-destructive"}>Δ {qty(diff)}</b></div>
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}
              <DataTable columns={columns} rows={checkRows} rowKey={(r) => `${r.source_system}|${r.check_name}`} dense maxHeight="56vh" caption="Data-quality checks" testId="checks-table"
                empty={<EmptyState compact title="No checks for this date" message={checks.source?.detail || "The DQ step has not run for this snapshot date."} />} />
            </div>
          )}
      </Card>
    </div>
  );
}

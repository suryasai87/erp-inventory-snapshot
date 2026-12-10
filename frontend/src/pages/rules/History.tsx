import { GitCommitVertical } from "lucide-react";
import { EmptyState, ErrorState, SkeletonCard } from "../../components";
import { useApi } from "../../hooks/useApi";
import { dateTime } from "../../lib/format";
import type { RuleVersion } from "../../lib/types";
import { useEffect } from "react";

/** Rule-version timeline (GET /api/rules/history), newest first. */
export function VersionHistory({ current, tick }: { current: number | null; tick: number }) {
  const q = useApi<{ versions: RuleVersion[] }>("/rules/history");
  const { reload } = q;
  useEffect(() => { if (tick) reload(); }, [tick, reload]);
  const versions = [...(q.data?.versions ?? [])].sort((a, b) => b.rule_version - a.rule_version);
  if (q.error && !q.data) return <ErrorState compact title="The version history could not load" error={q.error} onRetry={q.reload} />;
  if (!q.data) return <SkeletonCard lines={4} />;
  if (!versions.length) return <EmptyState compact title="No versions recorded" />;
  return (
    <ol className="relative space-y-3 border-l border-border pl-5" data-testid="version-history">
      {versions.map((v) => (
        <li key={v.rule_version} className="relative" data-testid="version">
          <span className={`absolute -left-[27px] top-0.5 grid h-5 w-5 place-items-center rounded-full ring-4 ring-background ${v.rule_version === current ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground"}`}>
            <GitCommitVertical size={12} />
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-ui-sm font-bold">v{v.rule_version}</span>
            {v.rule_version === current && <span className="rounded bg-primary/15 px-1.5 text-ui-2xs font-bold text-primary">in force</span>}
            {v.request_id != null && <span className="font-mono text-ui-2xs text-muted-foreground">request #{v.request_id}</span>}
          </div>
          <p className="text-ui-xs">{v.summary}</p>
          <p className="font-mono text-ui-2xs text-muted-foreground">{v.approved_by} · {dateTime(v.approved_at)}</p>
        </li>
      ))}
    </ol>
  );
}

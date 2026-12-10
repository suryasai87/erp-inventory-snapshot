import { ExternalLink, MapPin } from "lucide-react";
import { useApi } from "../../hooks/useApi";
import type { PlatformResources } from "../../lib/types";

/** Deep links to every workspace resource this deployment runs on (GET /api/platform/resources). Never fails the page. */
export function WhereItRuns() {
  const { data, error, loading } = useApi<PlatformResources>("/platform/resources");
  const groups = (data?.groups ?? []).filter((g) => g && Array.isArray(g.links) && g.links.length > 0);
  if (loading && !data) return <p className="text-ui-xs text-muted-foreground" role="status">Looking up the workspace resources…</p>;
  if (error || groups.length === 0) {
    return (
      <p className="text-ui-xs text-muted-foreground" data-testid="where-it-runs-unavailable">
        Resource links are unavailable right now — the rest of the app is unaffected.
      </p>
    );
  }
  return (
    <section data-testid="where-it-runs">
      <p className="mb-3 flex items-center gap-1.5 text-ui-xs text-muted-foreground"><MapPin size={13} className="text-primary" />
        Every workspace resource this deployment uses. Links open in a new tab — {data?.note ? data.note.replace(/^./, (c) => c.toLowerCase()) : "opening a link uses your own permissions."}</p>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {groups.map((g) => (
          <div key={g.title} className="min-w-0 rounded-lg border border-border/80 bg-background/30 p-3" data-testid="resource-group">
            <div className="mb-1.5 text-ui-sm font-bold">{g.title}</div>
            {g.links.map((it, i) => (
              <div key={`${it.label}-${i}`} className="flex min-w-0 items-baseline justify-between gap-2 py-1">
                {it.url ? (
                  <a href={it.url} target="_blank" rel="noreferrer" data-testid="resource-link"
                    className="inline-flex min-w-0 items-start gap-1 break-words text-ui-xs font-medium text-primary hover:underline [overflow-wrap:anywhere]">
                    <span>{it.label}</span><ExternalLink size={11} className="mt-0.5 shrink-0" aria-label="opens in a new tab" />
                  </a>
                ) : <span className="break-words font-mono text-ui-xs [overflow-wrap:anywhere]">{it.label}</span>}
                {it.kind && <span className="shrink-0 font-mono text-ui-2xs text-muted-foreground">{it.kind.replace(/_/g, " ").toLowerCase()}</span>}
              </div>
            ))}
          </div>
        ))}
      </div>
    </section>
  );
}

import { Database, FileCode2, GitBranch, Layers, Network, Waypoints } from "lucide-react";
import { ReactNode, useMemo } from "react";
import { ErrorBoundary, ErrorState, PageHeader, SkeletonCard, SourcePill } from "../../components";
import { useAppState } from "../../context/AppState";
import { useApi } from "../../hooks/useApi";
import { num } from "../../lib/format";
import { ErExplorer, toErModel } from "../../modules/datamodel";
import { SourceCatalogue } from "./SourceCatalogue";

/** The model contract pill: /api/data-model is generated from the model/*.yml the app ships with. */
function ContractPill() {
  return (
    <span data-testid="contract-pill" title="Generated from the model contract (model/*.yml) shipped with the app"
      className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border border-primary/40 bg-primary/10 px-2.5 py-1 text-ui-xs font-semibold text-primary">
      <FileCode2 size={13} /> Model contract · model/*.yml
    </span>
  );
}

export default function DataModel() {
  const { theme } = useAppState();
  const q = useApi<Record<string, unknown>>("/data-model");
  const model = useMemo(() => (q.data ? toErModel(q.data) : null), [q.data]);
  const rawTables = useMemo(() => (Array.isArray(q.data?.tables) ? (q.data!.tables as { name: string }[]) : []), [q.data]);
  const pill = q.source ? <SourcePill source={q.source} /> : q.data ? <ContractPill /> : null;
  const stats: [string, number, ReactNode][] = model ? [
    ["Unity Catalog tables", model.tables.filter((t) => t.store === "uc").length, <Layers size={14} key="i" />],
    ["Lakebase tables", model.tables.filter((t) => t.store === "lakebase").length, <Database size={14} key="i" />],
    ["Domains", model.domains.length, <Network size={14} key="i" />],
    ["Logical foreign keys", model.relationships.length, <GitBranch size={14} key="i" />],
  ] : [];
  return (
    <div data-testid="data-model-page" className="space-y-4">
      <PageHeader title="Data Model" icon={<Waypoints size={18} />} pill={pill}
        why="Architecture → domains → entities → columns: the six ERPs outside the boundary, bronze → silver → gold in Unity Catalog, and the Lakebase stores the app reads and writes." />
      {q.error && !q.data ? <ErrorState title="The data model could not load" error={q.error} onRetry={q.reload} />
        : !model ? <SkeletonCard lines={12} />
        : (
          <>
            <div className="flex flex-wrap gap-2" data-testid="data-model-stats">
              {stats.map(([label, v, icon]) => (
                <span key={label} className="glass inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-ui-xs">
                  <span className="text-primary">{icon}</span><span className="num text-ui-md font-medium">{num(v)}</span><span className="text-muted-foreground">{label}</span>
                </span>
              ))}
            </div>
            {model.tables.length === 0 ? (
              <ErrorState title="The data-model API answered without tables" error="Nothing to draw — the shipped model/*.yml may be missing from the app bundle." onRetry={q.reload} />
            ) : (
              <ErrorBoundary label="The data-model explorer">
                <ErExplorer model={model} dark={theme === "dark"} filePrefix="erpinv-data-model" height="min(74vh, 780px)" />
              </ErrorBoundary>
            )}
            <p className="text-ui-2xs text-muted-foreground">{model.footnote}</p>
            <SourceCatalogue tables={rawTables} />
          </>
        )}
    </div>
  );
}

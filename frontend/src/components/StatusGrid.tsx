import { Fragment, useMemo } from "react";
import { shortDate } from "../lib/format";

export interface GridCell {
  /** column key — a date */
  x: string;
  /** row key — an ERP */
  y: string;
  status: string;
  /** Tooltip text (effective extract date, rows, …). */
  title: string;
}

const COLOR: Record<string, string> = {
  OK: "hsl(var(--success))",
  CARRIED_FORWARD: "hsl(var(--warning))",
  MISSING: "hsl(var(--destructive))",
};

/** Date × ERP status heatmap (CSS grid of buttons): OK green, CARRIED_FORWARD amber, MISSING red, no row muted. */
export function StatusGrid({ cells, xOrder, yOrder, yLabel = (y) => y, onCellClick, selectedX, cellSize = 12, testId = "status-grid" }: {
  cells: GridCell[];
  xOrder?: string[];
  yOrder?: string[];
  yLabel?: (y: string) => string;
  onCellClick?: (c: GridCell) => void;
  selectedX?: string | null;
  cellSize?: number;
  testId?: string;
}) {
  const { xs, ys, map } = useMemo(() => {
    const xs = xOrder ?? [...new Set(cells.map((c) => c.x))].sort();
    const ys = yOrder ?? [...new Set(cells.map((c) => c.y))].sort();
    return { xs, ys, map: new Map(cells.map((c) => [`${c.x}|${c.y}`, c])) };
  }, [cells, xOrder, yOrder]);
  if (!xs.length || !ys.length) return null;
  const every = Math.max(1, Math.ceil(xs.length / 10));
  return (
    <div className="overflow-x-auto pb-1" data-testid={testId}>
      <div className="inline-grid gap-[2px]" style={{ gridTemplateColumns: `auto repeat(${xs.length}, ${cellSize}px)` }}>
        <div />
        {xs.map((x, i) => (
          <div key={x} className="relative h-4 whitespace-nowrap font-mono text-[9.5px] leading-4 text-muted-foreground">
            {i % every === 0 ? <span className="absolute left-0">{shortDate(x)}</span> : null}
          </div>
        ))}
        {ys.map((y) => (
          <Fragment key={y}>
            <div className="whitespace-nowrap pr-2 text-right text-ui-xs text-muted-foreground" style={{ lineHeight: `${cellSize + 4}px` }}>{yLabel(y)}</div>
            {xs.map((x) => {
              const c = map.get(`${x}|${y}`);
              const label = c ? c.title : `${shortDate(x)} · ${yLabel(y)}: no load recorded`;
              return (
                <button key={`${x}|${y}`} type="button" title={label} aria-label={label} data-testid="grid-cell" data-status={c?.status ?? "NONE"}
                  disabled={!onCellClick || !c} onClick={c && onCellClick ? () => onCellClick(c) : undefined}
                  className={`rounded-[2px] border transition hover:scale-125 disabled:cursor-default ${selectedX === x ? "border-foreground" : "border-transparent"}`}
                  style={{ width: cellSize, height: cellSize + 4, background: c ? COLOR[c.status] ?? "hsl(var(--muted-foreground))" : "hsl(var(--muted))", opacity: c ? 0.9 : 0.5 }} />
              );
            })}
          </Fragment>
        ))}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-3 text-ui-2xs text-muted-foreground">
        {Object.entries(COLOR).map(([k, c]) => <span key={k} className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: c }} />{k.replace(/_/g, " ").toLowerCase()}</span>)}
        <span className="inline-flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-muted" />no load recorded</span>
      </div>
    </div>
  );
}

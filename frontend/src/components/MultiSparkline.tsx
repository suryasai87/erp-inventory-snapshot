export interface SparkSeries { key: string; label: string; color: string; values: (number | null | undefined)[]; dashed?: boolean }

/** Several series on one tiny shared-scale SVG (e.g. on hand vs nettable over 90 days), with a text legend. */
export function MultiSparkline({ series, width = 320, height = 64, label, testId = "multi-sparkline" }: {
  series: SparkSeries[];
  width?: number;
  height?: number;
  label: string;
  testId?: string;
}) {
  const all = series.flatMap((s) => s.values).filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  const n = Math.max(0, ...series.map((s) => s.values.length));
  if (all.length < 2 || n < 2) return <p className="text-ui-xs text-muted-foreground" data-testid={`${testId}-empty`}>Not enough history for a trend.</p>;
  let min = Math.min(...all, 0);
  let max = Math.max(...all);
  if (max - min < 1e-9) { min -= 0.5; max += 0.5; }
  const pad = 3;
  const x = (i: number) => pad + (i / (n - 1)) * (width - pad * 2);
  const y = (v: number) => pad + (1 - (v - min) / (max - min)) * (height - pad * 2);
  return (
    <figure data-testid={testId}>
      <svg width="100%" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label={label} className="overflow-visible" style={{ height }}>
        {series.map((s) => {
          const pts = s.values.map((v, i) => ({ i, v })).filter((p): p is { i: number; v: number } => typeof p.v === "number" && Number.isFinite(p.v));
          if (pts.length < 2) return null;
          const d = pts.map((p, k) => `${k ? "L" : "M"}${x(p.i).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
          return <path key={s.key} d={d} fill="none" stroke={s.color} strokeWidth={1.8} strokeDasharray={s.dashed ? "4 3" : undefined} vectorEffect="non-scaling-stroke" strokeLinejoin="round" />;
        })}
      </svg>
      <figcaption className="mt-1 flex flex-wrap gap-3 text-ui-2xs text-muted-foreground">
        {series.map((s) => <span key={s.key} className="inline-flex items-center gap-1"><span className="h-0.5 w-3 rounded" style={{ background: s.color }} />{s.label}</span>)}
      </figcaption>
    </figure>
  );
}

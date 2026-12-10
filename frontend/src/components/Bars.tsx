import { motion } from "framer-motion";
import { ReactNode } from "react";

export interface BarDatum {
  key: string;
  label: ReactNode;
  value: number;
  /** Text shown at the bar end (formatted value). */
  valueText: string;
  /** Second line (e.g. quantity). */
  sub?: ReactNode;
  color?: string;
  title?: string;
}

/** Horizontal bar list (animated widths, no chart lib) — accessible as a list with values in text. */
export function BarList({ data, testId = "bar-list", max: maxProp }: { data: BarDatum[]; testId?: string; max?: number }) {
  const max = maxProp ?? Math.max(1e-9, ...data.map((d) => Math.abs(d.value)));
  return (
    <ul className="space-y-2" data-testid={testId}>
      {data.map((d, i) => (
        <li key={d.key} data-testid={`${testId}-item`} title={d.title} className="grid grid-cols-[minmax(0,11rem)_1fr_auto] items-center gap-3">
          <span className="truncate text-ui-xs font-medium">{d.label}</span>
          <span className="relative h-5 overflow-hidden rounded-md bg-muted/70">
            <motion.span className="absolute inset-y-0 left-0 rounded-md" style={{ background: d.color ?? "hsl(var(--primary))" }}
              initial={{ width: 0 }} animate={{ width: `${Math.max(1.5, (Math.abs(d.value) / max) * 100)}%` }}
              transition={{ duration: 0.5, ease: "easeOut", delay: i * 0.04 }} />
          </span>
          <span className="min-w-[5.5rem] text-right">
            <span className="num block text-ui-sm font-medium">{d.valueText}</span>
            {d.sub && <span className="num block text-ui-2xs text-muted-foreground">{d.sub}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

export interface SplitPart { key: string; label: ReactNode; value: number; valueText: string; color: string }

/** One stacked bar split into parts (e.g. consignment vs internal) with a legend underneath. */
export function SplitBar({ parts, testId = "split-bar", label }: { parts: SplitPart[]; testId?: string; label: string }) {
  const total = parts.reduce((s, p) => s + Math.max(0, p.value), 0) || 1;
  return (
    <div data-testid={testId}>
      <div className="flex h-4 overflow-hidden rounded-full bg-muted" role="img" aria-label={`${label}: ${parts.map((p) => `${typeof p.label === "string" ? p.label : p.key} ${p.valueText}`).join(", ")}`}>
        {parts.map((p, i) => (
          <motion.span key={p.key} style={{ background: p.color }} initial={{ width: 0 }} animate={{ width: `${(Math.max(0, p.value) / total) * 100}%` }}
            transition={{ duration: 0.55, ease: "easeOut", delay: i * 0.06 }} />
        ))}
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-ui-xs">
        {parts.map((p) => (
          <li key={p.key} className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm" style={{ background: p.color }} aria-hidden />
            <span className="text-muted-foreground">{p.label}</span>
            <span className="num font-medium">{p.valueText}</span>
            <span className="num text-muted-foreground">({Math.round((Math.max(0, p.value) / total) * 100)}%)</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

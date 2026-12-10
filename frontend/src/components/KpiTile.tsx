import { motion } from "framer-motion";
import { Info } from "lucide-react";
import { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Skeleton } from "./Skeleton";
import { Sparkline } from "./Sparkline";
import { Tooltip } from "./Tooltip";

export interface KpiTileProps {
  label: string;
  /** Already formatted value (formatting lives with the caller: USD compact, qty + UOM, %). */
  value: ReactNode;
  /** Definition shown in the info tooltip (the fact vocabulary: on hand, nettable, …). */
  definition?: ReactNode;
  hint?: ReactNode;
  icon?: ReactNode;
  loading?: boolean;
  /** Deep link (makes the tile clickable). */
  to?: string;
  tone?: "default" | "warning" | "danger" | "success";
  spark?: (number | null)[];
  testId?: string;
}

const TONE_RING: Record<NonNullable<KpiTileProps["tone"]>, string> = {
  default: "",
  warning: "border-warning/45",
  danger: "border-destructive/45",
  success: "border-success/40",
};

/** KPI tile: label, value, definition tooltip, optional hint and sparkline. */
export function KpiTile(p: KpiTileProps) {
  return (
    <motion.div whileHover={p.to ? { y: -2 } : undefined} transition={{ type: "spring", stiffness: 520, damping: 30 }}
      data-testid={p.testId ?? "kpi-tile"}
      className={`glass relative flex h-full min-h-[100px] flex-col justify-between gap-2 rounded-xl p-3.5 ${p.to ? "card-hover" : ""} ${TONE_RING[p.tone ?? "default"]}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          {p.icon && <span className="shrink-0 text-muted-foreground">{p.icon}</span>}
          {p.to ? (
            <Link to={p.to} className="line-clamp-2 text-ui-xs font-semibold uppercase leading-tight tracking-wide text-muted-foreground outline-none after:absolute after:inset-0 after:rounded-xl after:content-[''] focus-visible:after:ring-2 focus-visible:after:ring-ring">{p.label}</Link>
          ) : (
            <span className="line-clamp-2 text-ui-xs font-semibold uppercase leading-tight tracking-wide text-muted-foreground">{p.label}</span>
          )}
        </div>
        {p.definition && (
          <span className="relative z-[1] shrink-0">
            <Tooltip width={300} content={<span className="block" data-testid="kpi-definition"><b className="block font-semibold">{p.label}</b><span className="mt-1 block text-muted-foreground">{p.definition}</span></span>}>
              <button type="button" aria-label={`Definition of ${p.label}`} className="rounded p-0.5 text-muted-foreground hover:text-foreground"
                onClick={(e) => { e.preventDefault(); e.stopPropagation(); }}>
                <Info size={13} />
              </button>
            </Tooltip>
          </span>
        )}
      </div>
      {p.loading ? <Skeleton className="h-8 w-24" /> : (
        <div className="flex items-end justify-between gap-2">
          <div className="num text-ui-3xl font-medium leading-none tracking-tight" data-testid="kpi-value">{p.value}</div>
          {p.spark && p.spark.length > 1 && <Sparkline values={p.spark} width={84} height={28} label={`${p.label} trend`} />}
        </div>
      )}
      <div className="min-h-[16px] truncate text-ui-2xs text-muted-foreground">{p.hint}</div>
    </motion.div>
  );
}

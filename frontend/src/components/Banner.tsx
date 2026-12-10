import { Info, TriangleAlert } from "lucide-react";
import { ReactNode } from "react";

/** Inline page banner: info (primary) or warning (amber). */
export function Banner({ tone = "info", title, children, actions, testId = "banner" }: { tone?: "info" | "warning"; title?: ReactNode; children?: ReactNode; actions?: ReactNode; testId?: string }) {
  const cls = tone === "warning" ? "border-warning/45 bg-warning/10" : "border-primary/35 bg-primary/8";
  return (
    <div role={tone === "warning" ? "alert" : "note"} data-testid={testId} data-tone={tone}
      className={`flex flex-wrap items-start gap-3 rounded-xl border px-4 py-3 ${cls}`}>
      {tone === "warning" ? <TriangleAlert size={17} className="mt-0.5 shrink-0 text-warning" /> : <Info size={17} className="mt-0.5 shrink-0 text-primary" />}
      <div className="min-w-0 flex-1 text-ui-sm">
        {title && <div className="font-semibold">{title}</div>}
        {children && <div className="text-muted-foreground">{children}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

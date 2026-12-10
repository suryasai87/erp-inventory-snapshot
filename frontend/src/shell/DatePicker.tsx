import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { useAppState } from "../context/AppState";
import { date, longDate } from "../lib/format";

/** Global snapshot-date picker (dates from /api/meta, newest first; default = latest). Drives every page. */
export function DatePicker() {
  const { meta, effectiveDate, setDate, isLatest } = useAppState();
  const dates = [...(meta?.dates ?? [])].sort().reverse();
  const i = effectiveDate ? dates.indexOf(effectiveDate) : -1;
  const older = i >= 0 && i < dates.length - 1 ? dates[i + 1] : null;
  const newer = i > 0 ? dates[i - 1] : null;
  const btn = "grid h-8 w-7 place-items-center text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-35 disabled:hover:bg-transparent";
  return (
    <div className="flex items-center gap-1.5" data-testid="date-picker">
      <CalendarDays size={15} className="hidden text-primary sm:block" aria-hidden />
      <div className="flex items-center overflow-hidden rounded-lg border border-border bg-card/70">
        <button type="button" className={btn} onClick={() => older && setDate(older)} disabled={!older} aria-label="Previous snapshot date" data-testid="date-prev"><ChevronLeft size={15} /></button>
        <label className="sr-only" htmlFor="snapshot-date">Snapshot date</label>
        <select id="snapshot-date" name="snapshot_date" data-testid="date-select" disabled={!dates.length}
          value={effectiveDate ?? ""} onChange={(e) => setDate(e.target.value || null)}
          className="h-8 w-[12.5rem] border-x border-border bg-transparent px-2 font-mono text-ui-xs font-medium text-foreground outline-none focus-visible:bg-accent">
          {!dates.length && <option value="">{effectiveDate ?? "Latest snapshot"}</option>}
          {dates.map((d, k) => <option key={d} value={d} title={longDate(d)}>{date(d)}{k === 0 ? " · latest" : ""}</option>)}
        </select>
        <button type="button" className={btn} onClick={() => newer && setDate(newer)} disabled={!newer} aria-label="Next snapshot date" data-testid="date-next"><ChevronRight size={15} /></button>
      </div>
      {!isLatest && (
        <button type="button" onClick={() => setDate(null)} data-testid="date-latest"
          className="h-8 rounded-lg border border-warning/45 bg-warning/10 px-2 text-ui-2xs font-bold uppercase tracking-wide text-warning hover:bg-warning/20"
          title="You are looking at a past snapshot — jump back to the latest">Back to latest</button>
      )}
    </div>
  );
}

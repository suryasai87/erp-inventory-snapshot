import { ChevronLeft, ChevronRight } from "lucide-react";
import { num } from "../lib/format";

/** "Rows 51–100 of 1,234" + page size select + prev / next (server-side paging). */
export function Pagination({ page, pageSize, total, onPage, onPageSize, sizes = [50, 100, 250], testId = "pagination" }: {
  page: number;
  pageSize: number;
  total: number;
  onPage: (p: number) => void;
  onPageSize?: (s: number) => void;
  sizes?: number[];
  testId?: string;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const to = Math.min(total, page * pageSize);
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-ui-xs text-muted-foreground" data-testid={testId}>
      <span data-testid={`${testId}-range`}>Rows <span className="font-mono text-foreground">{num(from)}–{num(to)}</span> of <span className="font-mono text-foreground">{num(total)}</span></span>
      <div className="flex items-center gap-2">
        {onPageSize && (
          <label className="flex items-center gap-1.5">
            <span>Page size</span>
            <select name="page_size" aria-label="Page size" value={pageSize} onChange={(e) => onPageSize(Number(e.target.value))}
              className="h-7 rounded-md border border-border bg-card px-1.5 text-ui-xs text-foreground">
              {sizes.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
        )}
        <button type="button" onClick={() => onPage(page - 1)} disabled={page <= 1} aria-label="Previous page"
          className="grid h-7 w-7 place-items-center rounded-md border border-border hover:bg-accent disabled:opacity-40"><ChevronLeft size={14} /></button>
        <span className="font-mono">Page {page} / {pages}</span>
        <button type="button" onClick={() => onPage(page + 1)} disabled={page >= pages} aria-label="Next page"
          className="grid h-7 w-7 place-items-center rounded-md border border-border hover:bg-accent disabled:opacity-40"><ChevronRight size={14} /></button>
      </div>
    </div>
  );
}

import { Filter, X } from "lucide-react";
import { useAppState } from "../context/AppState";
import { CATEGORIES, CATEGORY_LABEL, FAMILY_COLOR, FAMILY_LABEL, erpShort, sourcesOf } from "../lib/erp";

const CHIP = "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-ui-xs font-semibold transition";
const ON = "border-primary/60 bg-primary/15 text-foreground";
const OFF = "border-border text-muted-foreground hover:border-foreground/30 hover:text-foreground";

/** Global ERP + category filter chips (empty selection = all). Shown on the pages they apply to. */
export function GlobalFilters({ erp = true, category = true }: { erp?: boolean; category?: boolean }) {
  const { meta, erps, toggleErp, setErps, categories, toggleCategory, setCategories, clearFilters } = useAppState();
  const sources = sourcesOf(meta);
  const families = [...new Set(sources.map((s) => s.platform))];
  const cats = meta?.categories?.length ? meta.categories : [...CATEGORIES];
  const any = (erp && erps.length > 0) || (category && categories.length > 0);
  return (
    <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-border/70 bg-card/40 px-3 py-2" data-testid="global-filters">
      <span className="inline-flex items-center gap-1.5 text-ui-2xs font-bold uppercase tracking-[0.14em] text-muted-foreground"><Filter size={12} /> Filters</span>
      {erp && (
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="ERP filter">
          <button type="button" aria-pressed={erps.length === 0} onClick={() => setErps([])} className={`${CHIP} ${erps.length === 0 ? ON : OFF}`} data-testid="erp-chip-all">All ERPs</button>
          {families.map((f) => (
            <span key={f} className="inline-flex flex-wrap items-center gap-1 rounded-full border border-dashed border-border/80 py-0.5 pl-2 pr-0.5">
              <span className="text-[10px] font-bold uppercase tracking-wide" style={{ color: FAMILY_COLOR[f] ?? FAMILY_COLOR.ALL }}>{FAMILY_LABEL[f] ?? f}</span>
              {sources.filter((s) => s.platform === f).map((s) => (
                <button key={s.source_system} type="button" aria-pressed={erps.includes(s.source_system)} title={s.source_name}
                  onClick={() => toggleErp(s.source_system)} data-testid={`erp-chip-${s.source_system}`}
                  className={`${CHIP} ${erps.includes(s.source_system) ? ON : OFF}`}>{erpShort(s.source_system)}</button>
              ))}
            </span>
          ))}
        </div>
      )}
      {category && (
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Category filter">
          <button type="button" aria-pressed={categories.length === 0} onClick={() => setCategories([])} className={`${CHIP} ${categories.length === 0 ? ON : OFF}`} data-testid="cat-chip-all">All categories</button>
          {cats.map((c) => (
            <button key={c} type="button" aria-pressed={categories.includes(c)} title={CATEGORY_LABEL[c] ?? c}
              onClick={() => toggleCategory(c)} data-testid={`cat-chip-${c}`} className={`${CHIP} ${categories.includes(c) ? ON : OFF}`}>{c}</button>
          ))}
        </div>
      )}
      {any && (
        <button type="button" onClick={clearFilters} className="ml-auto inline-flex items-center gap-1 text-ui-xs font-semibold text-primary hover:underline" data-testid="filters-clear">
          <X size={12} /> Clear filters
        </button>
      )}
    </div>
  );
}

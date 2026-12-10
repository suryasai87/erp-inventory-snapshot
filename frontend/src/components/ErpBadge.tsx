import { erpShort, FAMILY_COLOR, familyOfErp } from "../lib/erp";
import type { Meta } from "../lib/types";

/** Compact ERP badge with the platform-family colour dot. */
export function ErpBadge({ code, meta, full = false }: { code: string; meta?: Meta | null; full?: boolean }) {
  const fam = familyOfErp(code, meta);
  const name = meta?.sources?.find((s) => s.source_system === code)?.source_name;
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-border bg-background/40 px-1.5 py-px text-ui-2xs font-semibold" title={name ?? code} data-testid="erp-badge">
      <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: FAMILY_COLOR[fam] ?? FAMILY_COLOR.ALL }} aria-hidden />
      {full && name ? name : erpShort(code)}
    </span>
  );
}

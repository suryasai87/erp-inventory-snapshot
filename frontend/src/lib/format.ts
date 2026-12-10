// Formatting helpers — every number on screen goes through one of these.
const DASH = "—";

const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** 0.873 → "87.3%" (ratios are 0–1 in the API). Values > 1 are treated as already-percent (87.3 → "87.3%"). */
export function pct(v: number | null | undefined, digits = 1): string {
  if (!isNum(v)) return DASH;
  const p = Math.abs(v) > 1 ? v : v * 100;
  return `${p.toFixed(digits)}%`;
}

export function num(v: number | null | undefined, digits = 0): string {
  if (!isNum(v)) return DASH;
  return v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** 12345 → "12.3K", 2_500_000 → "2.5M", 1.2e9 → "1.2B". */
export function compact(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(1)}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
  if (a >= 1e4) return `${(v / 1e3).toFixed(1)}K`;
  return num(v, a < 10 && v % 1 !== 0 ? 1 : 0);
}

/** USD, compact: 212_430_000 → "$212.4M", 85_200 → "$85.2K", 940 → "$940", -1_200_000 → "−$1.2M". */
export function usd(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  const sign = v < 0 ? "−" : "";
  const a = Math.abs(v);
  if (a >= 1e9) return `${sign}$${(a / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `${sign}$${(a / 1e6).toFixed(1)}M`;
  if (a >= 1e3) return `${sign}$${(a / 1e3).toFixed(1)}K`;
  return `${sign}$${a.toFixed(0)}`;
}

/** Full USD with cents: 1234.5 → "$1,234.50". */
export function usdFull(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  const sign = v < 0 ? "−" : "";
  return `${sign}$${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** Signed USD delta: "+$1.2M" / "−$85.0K" / "±$0". */
export function usdDelta(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  if (Math.abs(v) < 0.005) return "±$0";
  return `${v > 0 ? "+" : ""}${usd(v)}`;
}

/** Quantity (4 dp in the API): whole numbers without decimals, others to 2 dp, with the UOM when known. */
export function qty(v: number | null | undefined, uom?: string | null): string {
  if (!isNum(v)) return DASH;
  const whole = Math.abs(v - Math.round(v)) < 1e-6;
  const s = v.toLocaleString("en-US", { minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: whole ? 0 : 2 });
  return uom ? `${s} ${uom}` : s;
}

/** Compact quantity for tiles: 1_234_567 → "1.2M". */
export function qtyCompact(v: number | null | undefined, uom?: string | null): string {
  if (!isNum(v)) return DASH;
  const s = Math.abs(v) >= 1e4 ? compact(v) : qty(v);
  return uom ? `${s} ${uom}` : s;
}

/** Signed quantity delta. */
export function qtyDelta(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  if (Math.abs(v) < 1e-9) return "±0";
  return `${v > 0 ? "+" : "−"}${qty(Math.abs(v))}`;
}

function toDate(v: string | number | Date | null | undefined): Date | null {
  if (v === null || v === undefined || v === "") return null;
  const d = v instanceof Date ? v : typeof v === "number" ? new Date(v) : new Date(/^\d{4}-\d{2}-\d{2}$/.test(v) ? `${v}T00:00:00Z` : v);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** "2026-12-09" → "9 Dec 2026" (UTC). */
export function date(v: string | number | Date | null | undefined): string {
  const d = toDate(v);
  return d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : DASH;
}

/** "2026-12-09" → "9 Dec" (UTC) — chart axes. */
export function shortDate(v: string | number | Date | null | undefined): string {
  const d = toDate(v);
  return d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }) : DASH;
}

/** "2026-12-09" → "Wed 9 Dec 2026" (UTC) — the date picker. */
export function longDate(v: string | null | undefined): string {
  const d = toDate(v);
  return d ? d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : DASH;
}

/** ISO timestamp (or epoch ms) → "9 Dec 2026, 14:05 UTC". */
export function dateTime(v: string | number | Date | null | undefined): string {
  const d = toDate(v);
  if (!d) return DASH;
  const day = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  const t = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
  return `${day}, ${t} UTC`;
}

/** ISO date ± n days (UTC). */
export function addDays(iso: string, n: number): string {
  const d = toDate(iso);
  if (!d) return iso;
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

/** Whole days from a to b (b − a). */
export function daysBetween(a: string, b: string): number | null {
  const da = toDate(a), db = toDate(b);
  if (!da || !db) return null;
  return Math.round((db.getTime() - da.getTime()) / 86_400_000);
}

/** SNAKE_CASE / snake_case → "Snake case". */
export function humanize(v: string | null | undefined): string {
  if (!v) return DASH;
  const s = v.replace(/[_-]+/g, " ").trim().toLowerCase();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Column format kinds used by DataTable / KpiTile specs. */
export type FormatKind = "pct" | "num" | "compact" | "usd" | "usdFull" | "qty" | "date" | "datetime" | "text";
export const NUMERIC_FORMATS: FormatKind[] = ["pct", "num", "compact", "usd", "usdFull", "qty"];

export function formatValue(v: unknown, kind: FormatKind = "num"): string {
  switch (kind) {
    case "pct": return pct(v as number);
    case "num": return num(v as number);
    case "compact": return compact(v as number);
    case "usd": return usd(v as number);
    case "usdFull": return usdFull(v as number);
    case "qty": return qty(v as number);
    case "date": return date(v as string);
    case "datetime": return dateTime(v as string);
    default: return v === null || v === undefined || v === "" ? DASH : String(v);
  }
}

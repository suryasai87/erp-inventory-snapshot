// Snapshot Explorer state lives in the URL (deep-linkable: the Overview matrix links here with ERP + category).
// These helpers turn URL search params into the /api/snapshot query and back.
import { withQuery } from "../../lib/api";

export interface ExplorerFilters {
  source_system: string[];
  category: string[];
  holding: string;
  customer: string;
  item: string;
  non_nettable_only: boolean;
  sort: string | null;
  dir: "asc" | "desc";
  page: number;
  page_size: number;
}

export const PAGE_SIZES = [50, 100, 250] as const;
export const DEFAULT_SORT = "on_hand_value_usd";

const list = (v: string | null) => (v ? v.split(",").map((s) => s.trim()).filter(Boolean) : []);

export function filtersFrom(sp: URLSearchParams): ExplorerFilters {
  const size = Number(sp.get("page_size"));
  const page = Number(sp.get("page"));
  return {
    source_system: list(sp.get("source_system")),
    category: list(sp.get("category")),
    holding: sp.get("holding") ?? "",
    customer: sp.get("customer") ?? "",
    item: sp.get("item") ?? "",
    non_nettable_only: sp.get("non_nettable_only") === "true",
    sort: sp.get("sort") || DEFAULT_SORT,
    dir: sp.get("dir") === "asc" ? "asc" : "desc",
    page: Number.isFinite(page) && page >= 1 ? Math.floor(page) : 1,
    page_size: (PAGE_SIZES as readonly number[]).includes(size) ? size : 50,
  };
}

/** URL search params for the explorer (defaults omitted so links stay short). */
export function toSearch(f: ExplorerFilters): string {
  const s = withQuery("", {
    source_system: f.source_system, category: f.category, holding: f.holding, customer: f.customer, item: f.item,
    non_nettable_only: f.non_nettable_only ? "true" : undefined,
    sort: f.sort && f.sort !== DEFAULT_SORT ? f.sort : undefined, dir: f.dir !== "desc" ? f.dir : undefined,
    page: f.page > 1 ? f.page : undefined, page_size: f.page_size !== 50 ? f.page_size : undefined,
  });
  return s;
}

/** The filter part shared by /api/snapshot and /api/snapshot/export.csv. */
export function filterParams(f: ExplorerFilters, date: string | undefined) {
  return {
    date, source_system: f.source_system, category: f.category, holding: f.holding, customer: f.customer, item: f.item,
    non_nettable_only: f.non_nettable_only ? true : undefined,
  };
}

export function snapshotPath(f: ExplorerFilters, date: string | undefined): string {
  return withQuery("/snapshot", { ...filterParams(f, date), sort: f.sort ?? undefined, dir: f.dir, page: f.page, page_size: f.page_size });
}

export function exportPath(f: ExplorerFilters, date: string | undefined): string {
  return withQuery("/api/snapshot/export.csv", { ...filterParams(f, date), sort: f.sort ?? undefined, dir: f.dir });
}

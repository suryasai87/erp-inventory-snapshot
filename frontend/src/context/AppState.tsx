import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useApi } from "../hooks/useApi";
import { addDays } from "../lib/format";
import type { Meta, Me, Source } from "../lib/types";

export type Theme = "dark" | "light";

export interface AppState {
  theme: Theme;
  toggleTheme: () => void;
  me: Me | null;
  meLoaded: boolean;
  meta: Meta | null;
  metaSource: Source | null;
  /** The picked snapshot date; null = the latest (the API default, so the query omits `date`). */
  date: string | null;
  setDate: (d: string | null) => void;
  /** The date pages show: the picked date, else meta.latest_date. */
  effectiveDate: string | null;
  isLatest: boolean;
  /** Global ERP filter (empty = all six). */
  erps: string[];
  toggleErp: (code: string) => void;
  setErps: (codes: string[]) => void;
  /** Global category filter (empty = FG + RM + WIP). */
  categories: string[];
  toggleCategory: (code: string) => void;
  setCategories: (codes: string[]) => void;
  clearFilters: () => void;
}

const Ctx = createContext<AppState | null>(null);

export const STORAGE = { theme: "erpinv-theme", sidebar: "erpinv-sidebar-collapsed" } as const;

const read = (k: string): string | null => {
  try { return localStorage.getItem(k); } catch { return null; }
};
const write = (k: string, v: string) => {
  try { localStorage.setItem(k, v); } catch { /* private mode */ }
};

const toggle = (xs: string[], x: string) => (xs.includes(x) ? xs.filter((v) => v !== x) : [...xs, x]);

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(() => (read(STORAGE.theme) === "light" ? "light" : "dark"));
  const [date, setDateRaw] = useState<string | null>(null);
  const [erps, setErps] = useState<string[]>([]);
  const [categories, setCategories] = useState<string[]>([]);

  useEffect(() => {
    const el = document.documentElement;
    el.classList.toggle("dark", theme === "dark");
    el.classList.toggle("light", theme === "light");
    write(STORAGE.theme, theme);
  }, [theme]);

  const meQ = useApi<Me>("/me");
  const metaQ = useApi<Meta>("/meta");
  const latest = metaQ.data?.latest_date ?? null;

  // Picking the latest date is the same as "latest" (keeps queries on the API default).
  const setDate = useCallback((d: string | null) => setDateRaw(d && d === latest ? null : d), [latest]);
  const toggleTheme = useCallback(() => setTheme((t) => (t === "dark" ? "light" : "dark")), []);
  const toggleErp = useCallback((c: string) => setErps((xs) => toggle(xs, c)), []);
  const toggleCategory = useCallback((c: string) => setCategories((xs) => toggle(xs, c)), []);
  const clearFilters = useCallback(() => { setErps([]); setCategories([]); }, []);

  const value = useMemo<AppState>(() => ({
    theme, toggleTheme,
    me: meQ.data, meLoaded: !meQ.loading,
    meta: metaQ.data, metaSource: metaQ.source,
    date, setDate, effectiveDate: date ?? latest, isLatest: date === null || date === latest,
    erps, toggleErp, setErps, categories, toggleCategory, setCategories, clearFilters,
  }), [theme, toggleTheme, meQ.data, meQ.loading, metaQ.data, metaQ.source, date, setDate, latest, erps, toggleErp, categories, toggleCategory, clearFilters]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAppState(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAppState must be used inside <AppStateProvider>");
  return v;
}

/** The global query params every inventory read takes: `date` (omitted = latest), ERPs, categories. */
export function useGlobalQuery(opts: { erp?: boolean; category?: boolean } = {}) {
  const { date, erps, categories } = useAppState();
  return useMemo(() => ({
    date: date ?? undefined,
    source_system: opts.erp === false ? undefined : erps,
    category: opts.category === false ? undefined : categories,
  }), [date, erps, categories, opts.erp, opts.category]);
}

/** A trailing window ending at the picked date: `{from, to}` (both omitted for the latest → API default). */
export function useWindow(days = 90) {
  const { date } = useAppState();
  return useMemo(() => (date ? { from: addDays(date, -(days - 1)), to: date } : { from: undefined, to: undefined }), [date, days]);
}

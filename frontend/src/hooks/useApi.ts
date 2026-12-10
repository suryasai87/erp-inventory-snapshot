import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiGet, sourceOf } from "../lib/api";
import type { Source } from "../lib/types";

export interface ApiState<T> {
  data: T | null;
  /** Which tier served the read (`source` of the response; null when the endpoint carries none). */
  source: Source | null;
  loading: boolean;
  error: ApiError | null;
  /** Re-fetch (keeps the previous data on screen while loading). */
  reload: () => void;
}

/**
 * GET an /api path. `path = null` skips the request (e.g. until a required id is known). Re-fetches when `path`
 * changes or `reload()` is called; ignores stale responses (the last request wins).
 */
export function useApi<T>(path: string | null): ApiState<T> {
  const [state, setState] = useState<Omit<ApiState<T>, "reload">>({ data: null, source: null, loading: path !== null, error: null });
  const seq = useRef(0);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    const my = ++seq.current;
    if (path === null) {
      setState((s) => ({ ...s, loading: false }));
      return;
    }
    setState((s) => ({ ...s, loading: true, error: null }));
    apiGet<unknown>(path)
      .then((body) => {
        if (my !== seq.current) return;
        setState({ data: body as T, source: sourceOf(body), loading: false, error: null });
      })
      .catch((e: unknown) => {
        if (my !== seq.current) return;
        const err = e instanceof ApiError ? e : new ApiError(0, e instanceof Error ? e.message : String(e), "client");
        setState((s) => ({ ...s, loading: false, error: err }));
      });
  }, [path, tick]);

  return { ...state, reload };
}

/** A value that settles `ms` after the last change (search-as-you-type). */
export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

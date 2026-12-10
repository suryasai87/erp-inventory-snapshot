// Thin fetch layer for /api. Reads return plain JSON that carries `source`; writes throw ApiError with the
// server's {"error": {"code", "message"}} so pages can show 400 / 503 / 403 / 409 distinctly.
import type { Source, Tier } from "./types";

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, message: string, code = "error") {
    super(message || `Request failed (${status})`);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

/** Accepts "/overview", "overview" or "/api/overview" and returns "/api/overview". */
export function apiUrl(path: string): string {
  if (/^https?:\/\//.test(path)) return path;
  const p = path.startsWith("/") ? path : `/${path}`;
  return p.startsWith("/api/") || p === "/api" ? p : `/api${p}`;
}

export type QueryValue = string | number | boolean | null | undefined | readonly (string | number)[];

/** Build "path?a=1&b=x", skipping null / undefined / "" / [] values; arrays are comma-separated. */
export function withQuery(path: string, params: Record<string, QueryValue>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === null || v === undefined || v === "") continue;
    if (Array.isArray(v)) {
      if (v.length) q.set(k, v.join(","));
      continue;
    }
    q.set(k, String(v));
  }
  const s = q.toString().replace(/%2C/gi, ",");
  if (!s) return path;
  return `${path}${path.includes("?") ? "&" : "?"}${s}`;
}

async function parse(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/** Server error body → ApiError (contract shape first, FastAPI's {detail} second). */
export function toError(status: number, body: unknown): ApiError {
  if (body && typeof body === "object") {
    const b = body as Record<string, unknown>;
    const err = b.error && typeof b.error === "object" ? (b.error as Record<string, unknown>) : null;
    if (err) return new ApiError(status, typeof err.message === "string" ? err.message : `Request failed (${status})`, typeof err.code === "string" ? err.code : `http_${status}`);
    const detail = typeof b.detail === "string" ? b.detail : Array.isArray(b.detail) ? (b.detail as { msg?: string }[]).map((d) => d?.msg ?? JSON.stringify(d)).join("; ") : `Request failed (${status})`;
    return new ApiError(status, detail, typeof b.code === "string" ? b.code : `http_${status}`);
  }
  return new ApiError(status, typeof body === "string" && body.length < 300 && body ? body : `Request failed (${status})`, `http_${status}`);
}

export async function apiGet<T = unknown>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(apiUrl(path), { ...init, headers: { Accept: "application/json", ...(init?.headers || {}) } });
  } catch {
    throw new ApiError(0, "The app backend is unreachable — check your connection and retry.", "network");
  }
  const body = await parse(res);
  if (!res.ok) throw toError(res.status, body);
  return body as T;
}

export async function apiSend<T = unknown>(method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(apiUrl(path), {
      method,
      headers: { Accept: "application/json", ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "The app backend is unreachable — nothing was saved.", "network");
  }
  const parsed = await parse(res);
  if (!res.ok) throw toError(res.status, parsed);
  return parsed as T;
}

export const apiPost = <T = unknown>(path: string, body?: unknown) => apiSend<T>("POST", path, body);
export const apiDelete = <T = unknown>(path: string, body?: unknown) => apiSend<T>("DELETE", path, body);

const TIERS: Tier[] = ["lakebase", "warehouse", "snapshot"];

/** The `source` object of a read response, or null. */
export function sourceOf(body: unknown): Source | null {
  if (!body || typeof body !== "object") return null;
  const s = (body as { source?: unknown }).source;
  if (!s || typeof s !== "object") return null;
  const tier = (s as { tier?: unknown }).tier;
  if (!TIERS.includes(tier as Tier)) return null;
  const o = s as { detail?: unknown; as_of?: unknown };
  return { tier: tier as Tier, detail: typeof o.detail === "string" ? o.detail : "", as_of: typeof o.as_of === "string" ? o.as_of : null };
}

const RANK: Record<Tier, number> = { lakebase: 0, warehouse: 1, snapshot: 2 };

/** The most degraded of several reads (snapshot > warehouse > lakebase) — what a page header should admit to. */
export function worstSource(...sources: (Source | null | undefined)[]): Source | null {
  let out: Source | null = null;
  for (const s of sources) if (s && (!out || RANK[s.tier] > RANK[out.tier])) out = s;
  return out;
}

/** One-line, human message for a failed write, by status (400 → 503 → 403 → 409). */
export function writeErrorText(e: unknown): string {
  if (!(e instanceof ApiError)) return e instanceof Error ? e.message : String(e);
  const prefix: Record<number, string> = {
    400: "Not valid",
    403: "Not allowed",
    404: "Not found",
    409: "Conflict",
    503: "The governed store is unavailable",
  };
  const p = prefix[e.status];
  const code = e.code && !e.code.startsWith("http_") && e.code !== "error" ? ` (${e.code})` : "";
  return p ? `${p}${code}: ${e.message}` : e.message;
}

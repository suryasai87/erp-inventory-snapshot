import { render, RenderOptions, screen, waitFor } from "@testing-library/react";
import { ReactElement, ReactNode } from "react";
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router-dom";
import { expect, vi } from "vitest";
import { AppStateProvider } from "../context/AppState";
import { ROUTES } from "../routes";
import { ME_ADMIN, META, RESOURCES } from "./fixtures/api";

export type Fixture =
  | unknown
  | { __status: number; __body?: unknown }
  | { __reject: true }
  | ((url: string, init?: RequestInit) => unknown);

export interface FetchCall { method: string; url: string; path: string; query: URLSearchParams; body: unknown }

/**
 * Stub fetch. Keys are "/api/path" (exact path, any query) or "/api/path*" (prefix), optionally prefixed with a
 * method ("POST /api/rules/requests"). Method keys win over plain keys, then the longest key. A value of
 * {__status, __body} answers that status; {__reject: true} is a network failure; a function computes the fixture.
 * Unmatched URLs answer 404 {"error": {...}}.
 */
export function stubFetch(routes: Record<string, Fixture>) {
  const calls: FetchCall[] = [];
  const keys = Object.keys(routes).map((k) => {
    const m = /^(GET|POST|PUT|PATCH|DELETE)\s+(.+)$/.exec(k);
    const pattern = m ? m[2] : k;
    return { key: k, method: m ? m[1] : null, prefix: pattern.endsWith("*"), path: pattern.replace(/\*$/, "") };
  }).sort((a, b) => Number(!!b.method) - Number(!!a.method) || b.path.length - a.path.length);
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method || "GET").toUpperCase();
    const [path, qs = ""] = url.split("?");
    let body: unknown = undefined;
    if (typeof init?.body === "string") { try { body = JSON.parse(init.body); } catch { body = init.body; } }
    calls.push({ method, url, path, query: new URLSearchParams(qs), body });
    const hit = keys.find((k) => (!k.method || k.method === method) && (k.prefix ? path.startsWith(k.path) : path === k.path));
    let fx: unknown = hit ? routes[hit.key] : undefined;
    if (typeof fx === "function") fx = (fx as (u: string, i?: RequestInit) => unknown)(url, init);
    const o = fx as Record<string, unknown> | undefined;
    if (o && typeof o === "object" && "__reject" in o) throw new TypeError("Failed to fetch");
    const status = o && typeof o === "object" && "__status" in o ? (o.__status as number) : fx === undefined ? 404 : 200;
    const payload = o && typeof o === "object" && "__status" in o ? o.__body ?? { error: { code: "error", message: "error" } } : fx ?? { error: { code: "not_found", message: `no fixture for ${method} ${url}` } };
    return new Response(JSON.stringify(payload), { status, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return { fn, calls, last: (path: string, method = "GET") => [...calls].reverse().find((c) => c.path === path && c.method === method) };
}

/** Fixtures every page needs (identity, meta, resource links). */
export const BASE_FIXTURES: Record<string, Fixture> = { "/api/me": ME_ADMIN, "/api/meta": META, "/api/platform/resources": RESOURCES };

/** Render the whole app (shell + lazy routes) at `path` with the given fixtures on top of the base ones. */
export function renderApp(path: string, routes: Record<string, Fixture> = {}) {
  const stub = stubFetch({ ...BASE_FIXTURES, ...routes });
  const router = createMemoryRouter(ROUTES, { initialEntries: [path] });
  const utils = render(<AppStateProvider><RouterProvider router={router} /></AppStateProvider>);
  return { ...utils, ...stub, router };
}

/** Render a component inside MemoryRouter + AppStateProvider. */
export function renderWithApp(ui: ReactElement, { route = "/", ...opts }: { route?: string } & Omit<RenderOptions, "wrapper"> = {}) {
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[route]}><AppStateProvider>{children}</AppStateProvider></MemoryRouter>
  );
  return render(ui, { wrapper: Wrapper, ...opts });
}

/** Wait until the page's source pill shows a tier. */
export async function expectTier(tier: "lakebase" | "warehouse" | "snapshot") {
  await waitFor(() => expect(screen.getAllByTestId("source-pill")[0]).toHaveAttribute("data-tier", tier), { timeout: 5000 });
}

export const SLOW = { timeout: 6000 };

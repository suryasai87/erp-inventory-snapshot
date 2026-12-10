import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  ADMINS, AUDIT, CUSTOMERS, DQ_AUDIT, DQ_CHECKS, ITEMS, ME_USER, OVERVIEW, OVERVIEW_S1, REQUESTS, RULES, RULES_HISTORY, RUNS, S1_DATE, SNAPSHOT, TREND,
} from "../test/fixtures/api";
import dataModel from "../test/fixtures/dataModel.json";
import { renderApp, SLOW } from "../test/render";
import { ALL_ITEMS, NAV } from "./nav";

const ALL = {
  "/api/overview": OVERVIEW, "/api/trend": TREND, "/api/snapshot": SNAPSHOT, "/api/customers": CUSTOMERS, "/api/items": ITEMS,
  "/api/dq/audit": DQ_AUDIT, "/api/dq/checks": DQ_CHECKS, "/api/rules": RULES, "/api/rules/history": RULES_HISTORY, "/api/rules/requests": REQUESTS,
  "/api/data-model": dataModel, "/api/admin/admins": ADMINS, "/api/admin/runs": RUNS, "/api/admin/audit": AUDIT,
};

describe("app shell", () => {
  it("serves How It Works at / and lists the pages in the agreed order", async () => {
    renderApp("/", ALL);
    expect(await screen.findByTestId("how-it-works", {}, SLOW)).toBeInTheDocument();
    for (const s of NAV.map((x) => x.id)) expect(screen.getByTestId(`nav-section-${s}`)).toBeInTheDocument();
    const nav = within(screen.getByTestId("sidebar"));
    await nav.findByTestId("nav-admin");
    const hrefs = nav.getAllByRole("link").map((a) => a.getAttribute("href"));
    expect(hrefs).toEqual(["/", "/overview", "/snapshot", "/customers", "/items", "/quality", "/rules", "/data-model", "/admin"]);
    expect(screen.getByTestId("nav-how-it-works")).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("Orthova Medical (synthetic)")).toBeInTheDocument();
  });

  it("hides Admin from non-admins (from /api/me)", async () => {
    renderApp("/overview", { ...ALL, "/api/me": ME_USER });
    await screen.findByTestId("user-chip");
    expect(screen.queryByTestId("nav-admin")).not.toBeInTheDocument();
    expect(screen.getByTestId("user-chip")).not.toHaveTextContent("admin");
  });

  it("theme toggle and sidebar collapse persist", async () => {
    renderApp("/overview", ALL);
    await screen.findByTestId("overview-page", {}, SLOW);
    fireEvent.click(screen.getByTestId("theme-toggle"));
    expect(document.documentElement.classList.contains("light")).toBe(true);
    expect(localStorage.getItem("erpinv-theme")).toBe("light");
    fireEvent.click(screen.getByTestId("sidebar-collapse"));
    expect(screen.getByTestId("sidebar")).toHaveAttribute("data-collapsed", "true");
    expect(localStorage.getItem("erpinv-sidebar-collapsed")).toBe("true");
    fireEvent.click(screen.getByTestId("theme-toggle"));
  });

  it("the navbar date picker drives every page through context (latest = API default, a past date is sent)", async () => {
    const r = renderApp("/overview", { ...ALL, "/api/overview": (url: string) => (url.includes(`date=${S1_DATE}`) ? OVERVIEW_S1 : OVERVIEW) });
    await screen.findByTestId("kpi-on-hand", {}, SLOW);
    expect(r.last("/api/overview")!.query.get("date")).toBeNull(); // latest → omitted
    const select = await screen.findByTestId("date-select");
    await waitFor(() => expect(select).toHaveValue("2026-12-09"));
    fireEvent.change(select, { target: { value: S1_DATE } });
    await waitFor(() => expect(r.last("/api/overview")!.query.get("date")).toBe(S1_DATE));
    expect(r.last("/api/trend")!.query.get("to")).toBe(S1_DATE);
    expect(r.last("/api/trend")!.query.get("from")).toBe("2026-08-24");
    await waitFor(() => expect(screen.getAllByTestId("freshness-chip").find((c) => c.textContent?.includes("JDE AMER"))).toHaveAttribute("data-status", "CARRIED_FORWARD"));
    // the same date follows the user to another page
    fireEvent.click(screen.getByTestId("nav-quality"));
    await waitFor(() => expect(r.last("/api/dq/checks")?.query.get("date")).toBe(S1_DATE), SLOW);
    fireEvent.click(screen.getByTestId("date-latest"));
    await waitFor(() => expect(r.last("/api/dq/checks")!.query.get("date")).toBeNull());
  });

  it("global ERP + category chips filter the reads of the pages they apply to", async () => {
    const r = renderApp("/overview", ALL);
    await screen.findByTestId("kpi-on-hand", {}, SLOW);
    fireEvent.click(screen.getByTestId("erp-chip-SAP_S4"));
    fireEvent.click(screen.getByTestId("erp-chip-JDE_EMEA"));
    fireEvent.click(screen.getByTestId("cat-chip-FG"));
    await waitFor(() => expect(r.last("/api/overview")!.url).toContain("source_system=SAP_S4,JDE_EMEA&category=FG"));
    fireEvent.click(screen.getByTestId("filters-clear"));
    await waitFor(() => expect(r.last("/api/overview")!.query.get("source_system")).toBeNull());
  });

  it("every registered page renders inside the shell (lazy routes + per-route error boundary)", async () => {
    const paths = [...ALL_ITEMS.map((i) => i.path), "/no-such-page"];
    const missing: string[] = [];
    for (const p of paths) {
      const { unmount } = renderApp(p, ALL);
      try {
        await waitFor(() => {
          expect(document.querySelector("[data-testid=page-skeleton]")).toBeNull();
          expect(document.querySelector("main h1, main [data-testid=not-found]")).not.toBeNull();
        }, SLOW);
      } catch {
        missing.push(p);
      }
      unmount();
    }
    expect(missing).toEqual([]);
  }, 60000);
});

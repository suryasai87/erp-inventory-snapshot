import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { OVERVIEW, OVERVIEW_EMPTY, OVERVIEW_S1, SRC_SNAPSHOT, SRC_WAREHOUSE, TREND } from "../../test/fixtures/api";
import { expectTier, renderApp, SLOW } from "../../test/render";

describe("Inventory Overview", () => {
  it("shows the KPI tiles in USD compact, the ERP × category matrix and the non-nettable statuses", async () => {
    renderApp("/overview", { "/api/overview": OVERVIEW, "/api/trend": TREND });
    expect(await screen.findByTestId("kpi-on-hand", {}, SLOW)).toHaveTextContent("$220.0M");
    expect(screen.getByTestId("kpi-nettable")).toHaveTextContent("$192.5M");
    expect(screen.getByTestId("kpi-non-nettable")).toHaveTextContent("$27.5M");
    expect(screen.getByTestId("kpi-nettable-pct")).toHaveTextContent("87.5%");
    expect(screen.getByTestId("kpi-expiring")).toHaveTextContent("1,284");
    expect(screen.getByTestId("kpi-customers")).toHaveTextContent("376");
    expect(screen.getByTestId("kpi-items")).toHaveTextContent("1,412");
    const cell = screen.getByTestId("matrix-cell-ORA_INTL-FG");
    expect(cell).toHaveTextContent("81.0% nettable");
    expect(screen.getByTestId("matrix-total")).toHaveTextContent("/ $220.0M");
    const statuses = within(screen.getByTestId("by-status")).getAllByTestId("by-status-item").map((li) => li.textContent);
    expect(statuses[0]).toContain("Expired lot"); // precedence order, Available and empty statuses left out
    expect(statuses.join(" ")).not.toContain("Available");
    expect(statuses.join(" ")).not.toContain("Quality hold");
    expect(screen.getByTestId("holding-on-hand")).toHaveTextContent("Customer consignment$71.0M(32%)");
    await expectTier("lakebase");
  });

  it("a matrix cell opens the Snapshot Explorer pre-filtered to that ERP and category", async () => {
    const r = renderApp("/overview", { "/api/overview": OVERVIEW, "/api/trend": TREND, "/api/snapshot": { __status: 503, __body: { error: { code: "x", message: "x" } } } });
    fireEvent.click(await screen.findByTestId("matrix-cell-SAP_S4-RM", {}, SLOW));
    await waitFor(() => expect(r.router.state.location.pathname).toBe("/snapshot"));
    expect(r.router.state.location.search).toBe("?source_system=SAP_S4&category=RM");
  });

  it("marks the carried-forward day in the trend and the freshness strip (S1)", async () => {
    renderApp("/overview", { "/api/overview": OVERVIEW_S1, "/api/trend": TREND });
    await screen.findByTestId("freshness", {}, SLOW);
    const jdeAmer = screen.getAllByTestId("freshness-chip").find((c) => c.textContent?.includes("JDE AMER"))!;
    expect(jdeAmer).toHaveAttribute("data-status", "CARRIED_FORWARD");
    expect(jdeAmer).toHaveTextContent("20 Nov");
    expect(screen.getByTestId("cf-dates")).toHaveTextContent("21 Nov");
    expect(screen.getByTestId("trend-chart")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "On hand by ERP" }));
    expect(screen.getByTestId("trend-chart")).toBeInTheDocument();
  });

  it("is honest about degraded reads: the worst tier of the page's reads wins (amber Snapshot)", async () => {
    renderApp("/overview", { "/api/overview": { ...OVERVIEW, source: SRC_WAREHOUSE }, "/api/trend": { ...TREND, source: SRC_SNAPSHOT } });
    await expectTier("snapshot");
    expect(screen.getAllByTestId("source-pill")[0]).toHaveAttribute("data-tone", "amber");
  });

  it("empty: a date outside the shipped snapshot says so instead of failing", async () => {
    renderApp("/overview", { "/api/overview": OVERVIEW_EMPTY, "/api/trend": { series: [], by_source: [], source: SRC_SNAPSHOT } });
    expect(await screen.findByTestId("empty-state", {}, SLOW)).toHaveTextContent("outside the shipped snapshot");
  });

  it("error: the backend is unreachable → error state with retry", async () => {
    let calls = 0;
    renderApp("/overview", { "/api/overview": () => (++calls === 1 ? { __reject: true } : OVERVIEW), "/api/trend": TREND });
    const err = await screen.findByTestId("error-state", {}, SLOW);
    expect(err).toHaveTextContent("unreachable");
    fireEvent.click(within(err).getByRole("button", { name: /Retry/ }));
    expect(await screen.findByTestId("kpi-on-hand", {}, SLOW)).toHaveTextContent("$220.0M");
  });
});

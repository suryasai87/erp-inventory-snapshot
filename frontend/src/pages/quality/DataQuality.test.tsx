import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DQ_AUDIT, DQ_CHECKS, S1_DATE } from "../../test/fixtures/api";
import { renderApp, SLOW } from "../../test/render";

describe("Data Quality", () => {
  it("load-audit heatmap date × ERP: OK green, carried forward amber, with the effective extract date (S1)", async () => {
    renderApp("/quality", { "/api/dq/audit": DQ_AUDIT, "/api/dq/checks": DQ_CHECKS });
    await screen.findByTestId("status-grid", {}, SLOW);
    const cells = screen.getAllByTestId("grid-cell");
    expect(cells).toHaveLength(18);
    const cf = cells.filter((c) => c.getAttribute("data-status") === "CARRIED_FORWARD");
    expect(cf).toHaveLength(1);
    expect(cf[0]).toHaveAttribute("title", expect.stringContaining("JD Edwards Americas 9.0: Carried forward · effective extract 20 Nov 2026"));
    expect(cf[0]).toHaveAttribute("title", expect.stringContaining("1,870 fact rows"));
    expect(screen.getByTestId("audit-counts")).toHaveTextContent("17 ok1 carried forward0 missing");
    expect(screen.getByTestId("audit-exceptions")).toHaveTextContent("JDE AMER");
  });

  it("DQ checks for the selected date: summary chips, FAIL/WARN first, reconciliation emphasised", async () => {
    renderApp("/quality", { "/api/dq/audit": DQ_AUDIT, "/api/dq/checks": DQ_CHECKS });
    const table = await screen.findByTestId("checks-table", {}, SLOW);
    expect(screen.getByTestId("checks-summary")).toHaveTextContent("4 pass2 warn0 fail");
    const rows = within(table).getAllByTestId("data-row");
    expect(rows[0]).toHaveTextContent("WARN");
    const recon = within(screen.getByTestId("reconciliation")).getAllByTestId("recon-item");
    expect(recon).toHaveLength(3);
    expect(recon[0]).toHaveAttribute("data-status", "PASS");
    expect(recon[0]).toHaveTextContent("Δ 0");
  });

  it("clicking a heatmap cell checks that date (the global date follows)", async () => {
    const r = renderApp("/quality", { "/api/dq/audit": DQ_AUDIT, "/api/dq/checks": DQ_CHECKS });
    await screen.findByTestId("status-grid", {}, SLOW);
    expect(r.last("/api/dq/checks")!.query.get("date")).toBeNull();
    const cf = screen.getAllByTestId("grid-cell").find((c) => c.getAttribute("data-status") === "CARRIED_FORWARD")!;
    fireEvent.click(cf);
    await waitFor(() => expect(r.last("/api/dq/checks")!.query.get("date")).toBe(S1_DATE));
    await waitFor(() => expect(screen.getByTestId("date-select")).toHaveValue(S1_DATE));
  });

  it("the ERP chips filter the audit and the checks client-side", async () => {
    renderApp("/quality", { "/api/dq/audit": DQ_AUDIT, "/api/dq/checks": DQ_CHECKS });
    await screen.findByTestId("checks-table", {}, SLOW);
    fireEvent.click(screen.getByTestId("erp-chip-JDE_AMER"));
    await waitFor(() => expect(screen.getAllByTestId("grid-cell")).toHaveLength(3));
    expect(screen.getByTestId("checks-summary")).toHaveTextContent("0 pass1 warn0 fail");
  });

  it("empty and error states", async () => {
    renderApp("/quality", { "/api/dq/audit": { __reject: true }, "/api/dq/checks": { ...DQ_CHECKS, rows: [], summary: { pass: 0, warn: 0, fail: 0 } } });
    expect(await screen.findByText("The load audit could not load", {}, SLOW)).toBeInTheDocument();
    expect(await screen.findByText("No checks for this date")).toBeInTheDocument();
  });
});

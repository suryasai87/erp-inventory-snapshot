import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { META, SRC_SNAPSHOT } from "../../test/fixtures/api";
import { expectTier, renderApp, SLOW } from "../../test/render";

describe("How It Works", () => {
  it("draws six ERPs in three platform families flowing to the snapshot, Lakebase and the app, with the governance loop", async () => {
    renderApp("/");
    await screen.findByTestId("how-it-works", {}, SLOW);
    const nodes = screen.getAllByTestId("flow-node").map((n) => n.getAttribute("data-node"));
    for (const id of ["JDE_APAC", "JDE_AMER", "JDE_EMEA", "ORA_INTL", "ORA_AMER", "SAP_S4", "bronze", "silver", "gold", "serving", "app", "rules", "rules_sync"]) expect(nodes).toContain(id);
    expect(screen.getAllByTestId("flow-group").map((g) => g.textContent)).toEqual(["JD Edwards E1", "Oracle EBS", "SAP S/4HANA", "Governance loop"]);
    expect(screen.getByTestId("grain-chip")).toHaveTextContent("date × ERP × customer × item × category");
    expect(screen.getByTestId("flow-card")).toHaveTextContent("Julian CYYDDD");
    expect(screen.getByTestId("flow-card")).toHaveTextContent("batch double count");
    expect(screen.getAllByTestId("flow-step").map((s) => s.textContent)).toEqual(expect.arrayContaining(["2", "3", "4", "5", "6", "7", "8", "9"]));
    expect(screen.getAllByTestId("step")).toHaveLength(6);
    expect(screen.getByTestId("steps")).toHaveTextContent("Governed nettable rules");
  });

  it("shows the fact contract and the stock-status precedence from /api/meta", async () => {
    renderApp("/");
    await screen.findByTestId("how-it-works", {}, SLOW);
    expect(screen.getByTestId("fact-grain")).toHaveTextContent("snapshot_date × source_system × customer_key × item_key × inventory_category");
    expect(screen.getByTestId("semi-additive")).toHaveTextContent("never across dates");
    const rows = screen.getAllByTestId("status-row");
    expect(rows).toHaveLength(META.stock_statuses.length);
    expect(rows[0]).toHaveTextContent("Expired lot");
    expect(rows[1]).toHaveTextContent("SPEME / CSPEM");
    expect(rows[8]).toHaveTextContent("Available (unrestricted)");
    await expectTier("lakebase");
  });

  it("Where it runs: links open in a new tab with the own-permissions note", async () => {
    renderApp("/");
    const panel = await screen.findByTestId("where-it-runs", {}, SLOW);
    expect(within(panel).getAllByTestId("resource-group")).toHaveLength(3);
    const links = within(panel).getAllByTestId("resource-link");
    expect(links).toHaveLength(3);
    for (const a of links) { expect(a).toHaveAttribute("target", "_blank"); expect(a).toHaveAttribute("rel", "noreferrer"); }
    expect(panel).toHaveTextContent("opening a link uses your own permissions");
    expect(panel).toHaveTextContent("Schema erp_inv_serving"); // no url → plain text, no link
  });

  it("never fails: resources down → a quiet note; meta from the snapshot tier → amber pill", async () => {
    renderApp("/", { "/api/platform/resources": { __status: 500 }, "/api/meta": { ...META, source: SRC_SNAPSHOT } });
    expect(await screen.findByTestId("where-it-runs-unavailable", {}, SLOW)).toHaveTextContent("unavailable");
    await expectTier("snapshot");
    await waitFor(() => expect(screen.getByTestId("source-pill")).toHaveAttribute("data-tone", "amber"));
    expect(screen.getAllByTestId("flow-node").length).toBeGreaterThan(10);
  });
});

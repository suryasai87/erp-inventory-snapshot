import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import dataModel from "../../test/fixtures/dataModel.json";
import { renderApp, SLOW } from "../../test/render";

describe("Data Model page", () => {
  it("mounts the ER explorer from /api/data-model (lazy canvas) with stats and the contract pill", async () => {
    renderApp("/data-model", { "/api/data-model": dataModel });
    expect(await screen.findByTestId("erd-canvas", {}, SLOW)).toHaveAttribute("data-level", "architecture");
    expect(screen.getByTestId("contract-pill")).toHaveTextContent("Model contract");
    const stats = screen.getByTestId("data-model-stats");
    expect(stats).toHaveTextContent("Lakebase tables");
    expect(stats).toHaveTextContent(String(dataModel.relationships.length));
    fireEvent.click(screen.getByTestId("erd-level-domain"));
    await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", "domain"), SLOW);
  });

  it("lists the bronze source tables grouped by ERP family", async () => {
    renderApp("/data-model", { "/api/data-model": dataModel });
    const cat = await screen.findByTestId("source-catalogue", {}, SLOW);
    const jde = within(cat).getByTestId("family-JDE_E1");
    expect(jde).toHaveTextContent("JD Edwards E1");
    expect(within(jde).getAllByTestId("source-table")).toHaveLength(dataModel.tables.filter((t) => t.name.startsWith("jde_")).length);
    expect(within(cat).getByTestId("family-SAP_S4")).toHaveTextContent("sap_mchb");
    expect(within(cat).getByTestId("family-ALL")).toHaveTextContent("extract_manifest");
    const row = within(jde).getAllByTestId("source-table")[0];
    fireEvent.click(within(row).getByRole("button"));
    expect(within(row).getByRole("table", { name: "Columns of jde_f41021" })).toHaveTextContent("LIPQOH");
  });

  it("shows the read's own source pill when the endpoint carries one", async () => {
    renderApp("/data-model", { "/api/data-model": { ...dataModel, source: { tier: "warehouse", detail: "x", as_of: "2026-12-09" } } });
    await waitFor(() => expect(screen.getAllByTestId("source-pill")[0]).toHaveAttribute("data-tier", "warehouse"), SLOW);
  });

  it("error and empty payloads never crash the page", async () => {
    const a = renderApp("/data-model", { "/api/data-model": { __reject: true } });
    expect(await screen.findByTestId("error-state", {}, SLOW)).toHaveTextContent("could not load");
    a.unmount();
    renderApp("/data-model", { "/api/data-model": { domains: [], tables: [], relationships: [], architecture: { nodes: [], edges: [] } } });
    expect(await screen.findByText("The data-model API answered without tables", {}, SLOW)).toBeInTheDocument();
  });
});

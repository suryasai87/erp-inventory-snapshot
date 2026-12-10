import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import fixture from "../../test/fixtures/dataModel.json";
import { mockRaster } from "./__fixtures__/raster";
import { toErModel } from "./adapter";
import { ErExplorer } from "./ErExplorer";

const model = toErModel(fixture);
const SLOW = { timeout: 8000 };

async function canvasAt(level: string) {
  await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", level), SLOW);
  return screen.getByTestId("erd-canvas");
}

function setup() {
  render(<ErExplorer model={model} filePrefix="erpinv-data-model" sourceSlot={<span data-testid="src">Model contract</span>} />);
  return userEvent.setup();
}

describe("ErExplorer — zoom levels", () => {
  it("switches between Architecture, Domains, Entities and Columns", async () => {
    const user = setup();
    let c = await canvasAt("architecture");
    expect(c).toHaveAttribute("data-arch", String(model.architecture.nodes.length));
    expect(await screen.findByTestId("erd-arch-jde_e1")).toHaveTextContent("JD Edwards E1");
    expect(await screen.findByTestId("erd-arch-sap_s4")).toHaveTextContent("SAP S/4HANA");
    expect(screen.getByTestId("src")).toBeInTheDocument();
    expect(screen.getByTestId("erd-zoom-out")).toBeDisabled();

    await user.click(screen.getByRole("radio", { name: "Domains" }));
    c = await canvasAt("domain");
    expect(c).toHaveAttribute("data-domains", String(model.domains.length));
    expect(await screen.findByTestId("erd-domain-snapshot")).toHaveTextContent("Inventory snapshot");
    for (const l of ["bronze", "silver", "gold", "lakebase"]) expect(await screen.findByTestId(`erd-lane-${l}`)).toBeInTheDocument();
    expect(await screen.findByTestId("erd-ext-oracle_ebs")).toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: "Entities" }));
    c = await canvasAt("entity");
    expect(c).toHaveAttribute("data-tables", String(model.tables.length));
    expect(await screen.findByTestId("erd-table-erp_inv_gold.fact_inventory_snapshot_daily")).toHaveTextContent("Inventory snapshot fact (daily)");
    expect(await screen.findByTestId("erd-table-erp_inv_gold.fact_inventory_snapshot_daily")).not.toHaveTextContent("expiring_30d_qty");

    await user.click(screen.getByRole("radio", { name: "Columns" }));
    c = await canvasAt("column");
    expect(within(await screen.findByTestId("erd-table-erp_inv_gold.fact_inventory_snapshot_daily")).getByText("expiring_30d_qty")).toBeInTheDocument();
    expect(screen.getByTestId("erd-legend")).toHaveTextContent("Logical foreign key");
  });

  it("clicking zooms in (layer → domains → entities → columns); breadcrumb and Zoom out go back up", async () => {
    setup();
    await canvasAt("architecture");
    fireEvent.click(await screen.findByTestId("erd-arch-gold"));
    await canvasAt("domain");
    expect(screen.getByTestId("erd")).toHaveAttribute("data-focus", "gold");
    fireEvent.click(await screen.findByTestId("erd-domain-snapshot"));
    await canvasAt("entity");
    expect(screen.getByTestId("erd-focus-summary")).toHaveTextContent("The daily periodic snapshot at customer × item");
    fireEvent.click(await screen.findByTestId("erd-table-erp_inv_gold.fact_inventory_snapshot_daily"));
    await canvasAt("column");
    expect(screen.getByTestId("erd")).toHaveAttribute("data-focus", "snapshot › erp_inv_gold.fact_inventory_snapshot_daily");
    fireEvent.click(within(screen.getByTestId("erd-breadcrumb")).getByRole("button", { name: "Inventory snapshot" }));
    await canvasAt("entity");
    fireEvent.click(screen.getByTestId("erd-zoom-out"));
    await canvasAt("domain");
    fireEvent.click(screen.getByTestId("erd-fit"));
    fireEvent.click(within(screen.getByTestId("erd-breadcrumb")).getByRole("button", { name: "Architecture" }));
    await canvasAt("architecture");
    expect(screen.getByTestId("erd-zoom-out")).toBeDisabled();
  });

  it("a table at the Columns level opens the column drawer with types, keys and relationships", async () => {
    setup();
    await canvasAt("architecture");
    fireEvent.click(screen.getByRole("radio", { name: "Columns" }));
    await canvasAt("column");
    fireEvent.click(await screen.findByTestId("erd-table-erp_inv_gold.fact_inventory_snapshot_daily"));
    const dialog = await screen.findByTestId("erd-table-drawer");
    const cols = within(dialog).getByRole("table", { name: "Columns of fact_inventory_snapshot_daily" });
    expect(cols).toHaveTextContent("nettable_qty");
    expect(cols).toHaveTextContent("DECIMAL(18,4)");
    expect(within(dialog).getByTestId("erd-drawer-relationships")).toHaveTextContent("dim_item");
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("erd-table-drawer")).not.toBeInTheDocument(), SLOW);
  });

  it("an ERP outside the boundary opens its details instead of zooming", async () => {
    setup();
    await canvasAt("architecture");
    fireEvent.click(await screen.findByTestId("erd-arch-oracle_ebs"));
    const dialog = await screen.findByTestId("erd-arch-drawer");
    expect(dialog).toHaveTextContent("lot status overrides the subinventory status");
    expect(dialog).toHaveTextContent("Write-back");
    expect(await canvasAt("architecture")).toBeInTheDocument();
  });
});

describe("ErExplorer — export", () => {
  it("Export SVG and Download PNG (2×) save the current level", async () => {
    mockRaster();
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    const saved: { name: string; blob: Blob }[] = [];
    let last: Blob | null = null;
    Object.assign(URL, { createObjectURL: vi.fn((b: Blob) => { last = b; return "blob:x"; }), revokeObjectURL: vi.fn() });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { saved.push({ name: this.download, blob: last! }); });
    const user = setup();
    await canvasAt("architecture");
    await user.click(screen.getByRole("radio", { name: "Entities" }));
    await canvasAt("entity");
    await user.click(screen.getByTestId("erd-export-svg"));
    await waitFor(() => expect(screen.getByTestId("erd-export-status")).toHaveTextContent("Downloaded erpinv-data-model-entities.svg"), SLOW);
    const svg = await saved[0].blob.text();
    for (const t of ["fact_inventory_snapshot_daily", "nettable_rule", "jde_f41021", "inv_position_daily"]) expect(svg).toContain(t);
    await user.click(screen.getByTestId("erd-export-png"));
    await waitFor(() => expect(screen.getByTestId("erd-export-status")).toHaveTextContent("Downloaded erpinv-data-model-entities.png"), SLOW);
    expect(saved[1].blob.type).toBe("image/png");
  });

  it("a failing export says so and the explorer keeps working", async () => {
    vi.stubGlobal("Image", class { onerror: (() => void) | null = null; set src(_v: string) { setTimeout(() => this.onerror?.(), 0); } });
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() });
    const user = setup();
    await canvasAt("architecture");
    await user.click(screen.getByTestId("erd-export-png"));
    await waitFor(() => expect(screen.getByTestId("erd-export-status")).toHaveTextContent("Export failed"), SLOW);
    expect(screen.getByTestId("erd-export-png")).not.toBeDisabled();
  });
});

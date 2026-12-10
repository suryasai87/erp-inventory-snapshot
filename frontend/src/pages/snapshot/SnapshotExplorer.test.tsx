import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { OVERVIEW, S1_DATE, SNAPSHOT, SNAPSHOT_ROW, SNAPSHOT_ROW_PAST, SRC_SNAPSHOT, TREND } from "../../test/fixtures/api";
import { expectTier, renderApp, SLOW } from "../../test/render";
import { exportPath, filtersFrom, snapshotPath, toSearch } from "./query";

const FX = { "/api/snapshot": SNAPSHOT, "/api/snapshot/row": SNAPSHOT_ROW, "/api/overview": OVERVIEW, "/api/trend": TREND };

describe("explorer query helpers", () => {
  it("round-trips the URL and builds the API query", () => {
    const f = filtersFrom(new URLSearchParams("source_system=SAP_S4,JDE_EMEA&category=RM&holding=INTERNAL&non_nettable_only=true&sort=nettable_qty&dir=asc&page=3&page_size=100"));
    expect(f).toMatchObject({ source_system: ["SAP_S4", "JDE_EMEA"], category: ["RM"], holding: "INTERNAL", non_nettable_only: true, sort: "nettable_qty", dir: "asc", page: 3, page_size: 100 });
    expect(toSearch(f)).toBe("?source_system=SAP_S4,JDE_EMEA&category=RM&holding=INTERNAL&non_nettable_only=true&sort=nettable_qty&dir=asc&page=3&page_size=100");
    expect(snapshotPath(f, "2026-12-01")).toBe("/snapshot?date=2026-12-01&source_system=SAP_S4,JDE_EMEA&category=RM&holding=INTERNAL&non_nettable_only=true&sort=nettable_qty&dir=asc&page=3&page_size=100");
    expect(exportPath(f, undefined)).toBe("/api/snapshot/export.csv?source_system=SAP_S4,JDE_EMEA&category=RM&holding=INTERNAL&non_nettable_only=true&sort=nettable_qty&dir=asc");
    expect(filtersFrom(new URLSearchParams("page_size=7&page=-1"))).toMatchObject({ page: 1, page_size: 50, sort: "on_hand_value_usd", dir: "desc" });
  });
});

describe("Snapshot Explorer", () => {
  it("filters go into the query string (server-side), and the CSV export uses the same filters", async () => {
    const r = renderApp("/snapshot", FX);
    await screen.findByTestId("explorer-table", {}, SLOW);
    await waitFor(() => expect(screen.getAllByTestId("data-row")).toHaveLength(3));
    expect(r.last("/api/snapshot")!.url).toBe("/api/snapshot?sort=on_hand_value_usd&dir=desc&page=1&page_size=50");
    fireEvent.click(screen.getByTestId("f-erp-ORA_AMER"));
    fireEvent.click(screen.getByTestId("f-cat-FG"));
    fireEvent.change(screen.getByTestId("f-holding"), { target: { value: "CUSTOMER_CONSIGNMENT" } });
    fireEvent.click(screen.getByTestId("f-nn"));
    fireEvent.change(screen.getByTestId("f-customer"), { target: { value: "Northlake" } });
    await waitFor(() => expect(r.last("/api/snapshot")!.query.get("customer")).toBe("Northlake"), SLOW);
    const q = r.last("/api/snapshot")!.query;
    expect(q.get("source_system")).toBe("ORA_AMER");
    expect(q.get("category")).toBe("FG");
    expect(q.get("holding")).toBe("CUSTOMER_CONSIGNMENT");
    expect(q.get("non_nettable_only")).toBe("true");
    expect(q.get("page")).toBe("1");
    expect(r.router.state.location.search).toContain("source_system=ORA_AMER&category=FG&holding=CUSTOMER_CONSIGNMENT&customer=Northlake&non_nettable_only=true");
    expect(screen.getByTestId("export-csv")).toHaveAttribute("href",
      "/api/snapshot/export.csv?source_system=ORA_AMER&category=FG&holding=CUSTOMER_CONSIGNMENT&customer=Northlake&non_nettable_only=true&sort=on_hand_value_usd&dir=desc");
    fireEvent.click(screen.getByTestId("f-reset"));
    await waitFor(() => expect(r.last("/api/snapshot")!.query.get("source_system")).toBeNull());
  });

  it("sorts and pages on the server; shows totals for all matching rows", async () => {
    const r = renderApp("/snapshot", FX);
    await waitFor(() => expect(screen.getAllByTestId("data-row")).toHaveLength(3), SLOW);
    expect(screen.getByTestId("data-table-totals")).toHaveTextContent("1,234 rows");
    expect(screen.getByTestId("data-table-totals")).toHaveTextContent("$18.4M");
    expect(screen.getByTestId("pagination-range")).toHaveTextContent("1–50 of 1,234");
    fireEvent.click(screen.getByTestId("sort-nettable_qty"));
    await waitFor(() => expect(r.last("/api/snapshot")!.query.get("sort")).toBe("nettable_qty"));
    expect(r.last("/api/snapshot")!.query.get("dir")).toBe("desc");
    fireEvent.click(screen.getByTestId("sort-nettable_qty"));
    await waitFor(() => expect(r.last("/api/snapshot")!.query.get("dir")).toBe("asc"));
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() => expect(r.last("/api/snapshot")!.query.get("page")).toBe("2"));
    expect(r.last("/api/snapshot")!.query.get("sort")).toBe("nettable_qty");
    fireEvent.change(screen.getByLabelText("Page size"), { target: { value: "250" } });
    await waitFor(() => expect(r.last("/api/snapshot")!.query.get("page_size")).toBe("250"));
    expect(r.last("/api/snapshot")!.query.get("page")).toBe("1");
  });

  it("a deep link (Overview matrix) pre-filters ERP + category", async () => {
    const r = renderApp("/snapshot?source_system=SAP_S4&category=RM", FX);
    await waitFor(() => expect(r.last("/api/snapshot")?.query.get("source_system")).toBe("SAP_S4"), SLOW);
    expect(r.last("/api/snapshot")!.query.get("category")).toBe("RM");
    expect(await screen.findByTestId("f-erp-SAP_S4")).toHaveAttribute("aria-pressed", "true");
  });

  it("row click opens the drawer: status breakdown with nettable flags, history, lots with expiry chips", async () => {
    const r = renderApp("/snapshot", FX);
    await waitFor(() => expect(screen.getAllByTestId("data-row")).toHaveLength(3), SLOW);
    fireEvent.click(screen.getAllByTestId("data-row")[0]);
    const drawer = await screen.findByTestId("row-drawer");
    await within(drawer).findByTestId("status-breakdown");
    const q = r.last("/api/snapshot/row")!.query;
    expect(Object.fromEntries(q)).toEqual({ date: "2026-12-09", source_system: "ORA_AMER", customer_key: "ORA_AMER|40017", item_key: "ORA_AMER|88412", category: "FG" });
    const rows = within(drawer).getAllByTestId("breakdown-row");
    expect(rows[0]).toHaveTextContent("Expired lot");
    expect(rows[0]).toHaveTextContent("not nettable");
    expect(rows[1]).toHaveTextContent("Available");
    expect(within(rows[1]).getByLabelText("nettable")).toBeInTheDocument();
    expect(within(drawer).getByTestId("multi-sparkline")).toBeInTheDocument();
    const lots = within(drawer).getAllByTestId("lot-row");
    expect(lots).toHaveLength(3);
    expect(within(lots[0]).getAllByTestId("status-chip")[0]).toHaveTextContent("expired 30 Nov");
    expect(within(lots[1]).getAllByTestId("status-chip")[0]).toHaveTextContent("19 d");
    expect(within(lots[1]).getAllByTestId("status-chip")[0]).toHaveAttribute("data-tone", "warning");
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("row-drawer")).not.toBeInTheDocument(), SLOW);
  });

  it("on a past date the drawer explains that lots exist for the latest date only", async () => {
    renderApp("/snapshot", { ...FX, "/api/snapshot": { ...SNAPSHOT, date: S1_DATE, rows: SNAPSHOT.rows.map((x) => ({ ...x, snapshot_date: S1_DATE })) }, "/api/snapshot/row": SNAPSHOT_ROW_PAST });
    await waitFor(() => expect(screen.getAllByTestId("data-row")).toHaveLength(3), SLOW);
    fireEvent.click(screen.getAllByTestId("data-row")[0]);
    expect(await screen.findByTestId("lots-note")).toHaveTextContent("latest snapshot date only");
  });

  it("empty, degraded and error states", async () => {
    const empty = renderApp("/snapshot", { ...FX, "/api/snapshot": { ...SNAPSHOT, total: 0, rows: [], source: SRC_SNAPSHOT } });
    expect(await screen.findByTestId("empty-state", {}, SLOW)).toHaveTextContent("No rows match");
    await expectTier("snapshot");
    empty.unmount();
    renderApp("/snapshot", { ...FX, "/api/snapshot": { __reject: true } });
    expect(await screen.findByTestId("error-state", {}, SLOW)).toHaveTextContent("could not load");
  });
});

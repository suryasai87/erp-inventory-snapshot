import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CUSTOMER_DETAIL, CUSTOMERS, NORTHLAKE_SAP, SRC_SNAPSHOT } from "../../test/fixtures/api";
import { expectTier, renderApp, SLOW } from "../../test/render";

const sibling = { ...CUSTOMER_DETAIL, customer: { ...CUSTOMER_DETAIL.customer!, customer_key: NORTHLAKE_SAP, source_system: "SAP_S4", customer_name: "NORTHLAKE HEALTH SYS" }, siblings: [] };

describe("Customers", () => {
  it("lists consignment customers, searches as you type and can include company-held stock", async () => {
    const r = renderApp("/customers", { "/api/customers": CUSTOMERS, "/api/customers/*": CUSTOMER_DETAIL });
    await waitFor(() => expect(screen.getAllByTestId("data-row")).toHaveLength(3), SLOW);
    expect(screen.getAllByTestId("data-row")[0]).toHaveTextContent("Northlake Health System — Main OR");
    expect(screen.getByText("UNRESOLVED")).toBeInTheDocument(); // S7
    expect(r.last("/api/customers")!.query.get("include_internal")).toBeNull();
    fireEvent.change(screen.getByTestId("customer-search"), { target: { value: "GC-00001" } });
    await waitFor(() => expect(r.last("/api/customers")!.query.get("q")).toBe("GC-00001"), SLOW);
    fireEvent.click(screen.getByTestId("include-internal"));
    await waitFor(() => expect(r.last("/api/customers")!.query.get("include_internal")).toBe("true"));
    await expectTier("lakebase");
  });

  it("the global ERP chips filter the list (customers take no category)", async () => {
    const r = renderApp("/customers", { "/api/customers": CUSTOMERS });
    await waitFor(() => expect(screen.getAllByTestId("data-row")).toHaveLength(3), SLOW);
    expect(screen.queryByTestId("cat-chip-FG")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("erp-chip-ORA_AMER"));
    await waitFor(() => expect(r.last("/api/customers")!.query.get("source_system")).toBe("ORA_AMER"));
  });

  it("opens a customer: KPIs, expiring / expired lots and the same customer in other ERPs (S8)", async () => {
    const r = renderApp("/customers", {
      "/api/customers": CUSTOMERS,
      "/api/customers/*": (url: string) => (url.includes(encodeURIComponent(NORTHLAKE_SAP)) ? sibling : CUSTOMER_DETAIL),
    });
    await waitFor(() => expect(screen.getAllByTestId("data-row")).toHaveLength(3), SLOW);
    fireEvent.click(screen.getAllByTestId("data-row")[0]);
    const drawer = await screen.findByTestId("customer-drawer");
    await within(drawer).findByTestId("customer-kpis");
    expect(r.last("/api/customers/ORA_AMER%7C40017")).toBeDefined();
    expect(within(drawer).getByTestId("customer-kpis")).toHaveTextContent("$612.0K");
    const sibs = within(drawer).getAllByTestId("sibling");
    expect(sibs).toHaveLength(2);
    expect(within(drawer).getByTestId("siblings")).toHaveTextContent("GC-00001");
    expect(sibs[0]).toHaveTextContent("JD Edwards Americas 9.0");
    expect(within(drawer).getByTestId("expiry-risk")).toHaveTextContent("expired 3 EA");
    expect(within(drawer).getByTestId("expiry-risk")).toHaveTextContent("≤30 d 4 EA");
    expect(r.router.state.location.search).toContain("customer=ORA_AMER%7C40017");
    fireEvent.click(sibs[1]);
    await waitFor(() => expect(within(screen.getByTestId("customer-drawer")).getByRole("heading", { level: 2 })).toHaveTextContent("NORTHLAKE HEALTH SYS"), SLOW);
    expect(r.router.state.location.search).toContain(`customer=${encodeURIComponent(NORTHLAKE_SAP)}`);
  });

  it("empty and error states", async () => {
    const a = renderApp("/customers", { "/api/customers": { total: 0, rows: [], source: SRC_SNAPSHOT } });
    expect(await screen.findByTestId("empty-state", {}, SLOW)).toHaveTextContent("No customers match");
    a.unmount();
    renderApp("/customers", { "/api/customers": { __status: 500 } });
    expect(await screen.findByTestId("error-state", {}, SLOW)).toHaveTextContent("Customers could not load");
  });
});

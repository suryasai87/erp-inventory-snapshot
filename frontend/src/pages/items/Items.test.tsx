import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ITEM_DETAIL, ITEMS } from "../../test/fixtures/api";
import { renderApp, SLOW } from "../../test/render";

describe("Items", () => {
  it("lists items, searches, and the global category chips filter the read", async () => {
    const r = renderApp("/items", { "/api/items": ITEMS, "/api/items/*": ITEM_DETAIL });
    await waitFor(() => expect(screen.getAllByTestId("data-row")).toHaveLength(2), SLOW);
    expect(screen.getAllByTestId("data-row")[0]).toHaveTextContent("OK-HS-1204");
    fireEvent.click(screen.getByTestId("cat-chip-RM"));
    await waitFor(() => expect(r.last("/api/items")!.query.get("category")).toBe("RM"));
    fireEvent.change(screen.getByTestId("item-search"), { target: { value: "hip stem" } });
    await waitFor(() => expect(r.last("/api/items")!.query.get("q")).toBe("hip stem"), SLOW);
  });

  it("item detail: by customer, the global rollup across ERPs and the 90-day history", async () => {
    const r = renderApp("/items", { "/api/items": ITEMS, "/api/items/*": ITEM_DETAIL });
    await waitFor(() => expect(screen.getAllByTestId("data-row")).toHaveLength(2), SLOW);
    fireEvent.click(screen.getAllByTestId("data-row")[0]);
    const drawer = await screen.findByTestId("item-drawer");
    await within(drawer).findByTestId("item-global");
    expect(r.last("/api/items/ORA_AMER%7C88412")).toBeDefined();
    const g = within(drawer).getAllByTestId("global-row");
    expect(g).toHaveLength(2);
    expect(g[0]).toHaveTextContent("(this item)");
    expect(within(drawer).getByTestId("item-global")).toHaveTextContent("590 EA"); // 402 + 188 across ERPs
    expect(within(drawer).getByTestId("item-history")).toBeInTheDocument();
    expect(within(drawer).getByTestId("item-by-customer")).toHaveTextContent("Northlake Health System");
    fireEvent.click(within(g[1]).getByRole("button", { name: "HS-1204-EU" }));
    await waitFor(() => expect(r.router.state.location.search).toContain("item=ORA_INTL%7C120044"));
  });

  it("error state", async () => {
    renderApp("/items", { "/api/items": { __reject: true } });
    expect(await screen.findByTestId("error-state", {}, SLOW)).toHaveTextContent("Items could not load");
  });
});

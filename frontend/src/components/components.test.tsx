import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { SRC_LAKEBASE, SRC_SNAPSHOT, SRC_WAREHOUSE } from "../test/fixtures/api";
import { BarList, SplitBar } from "./Bars";
import { DataTable } from "./DataTable";
import { ErrorBoundary } from "./ErrorBoundary";
import { ErrorState } from "./ErrorState";
import FlowDiagram from "./FlowDiagram";
import { KpiTile } from "./KpiTile";
import { ConfirmModal } from "./Modal";
import { MultiSparkline } from "./MultiSparkline";
import { Pagination } from "./Pagination";
import { SourcePill, StorePill } from "./SourcePill";
import { StatusChip } from "./StatusChip";
import { StatusGrid } from "./StatusGrid";

describe("SourcePill", () => {
  it.each([
    [SRC_LAKEBASE, "Lakebase · serving", "green"],
    [SRC_WAREHOUSE, "Warehouse · Unity Catalog", "blue"],
    [SRC_SNAPSHOT, "Snapshot", "amber"],
  ] as const)("labels the %s tier", (src, label, tone) => {
    render(<SourcePill source={src} />);
    const pill = screen.getByTestId("source-pill");
    expect(pill).toHaveTextContent(label);
    expect(pill).toHaveAttribute("data-tier", src.tier);
    expect(pill).toHaveAttribute("data-tone", tone);
  });

  it("is amber for the snapshot tier and explains why on hover", () => {
    render(<SourcePill source={SRC_SNAPSHOT} />);
    const pill = screen.getByTestId("source-pill");
    expect(pill.className).toContain("text-warning");
    fireEvent.mouseEnter(pill.parentElement!);
    expect(screen.getByTestId("source-detail")).toHaveTextContent("shipped snapshot");
  });

  it("renders nothing without a source; StorePill flags the read-only store", () => {
    const { container } = render(<SourcePill source={null} />);
    expect(container).toBeEmptyDOMElement();
    render(<StorePill available={false} />);
    expect(screen.getByTestId("store-pill")).toHaveAttribute("data-available", "false");
  });
});

describe("DataTable", () => {
  const rows = [{ id: "a", v: 3, n: "Alpha" }, { id: "b", v: 10, n: "Bravo" }, { id: "c", v: null as number | null, n: "Charlie" }];
  const cols = [{ key: "n", header: "Name", footer: "Totals" }, { key: "v", header: "Value", format: "usd" as const, footer: "$13" }];

  it("sorts client-side desc → asc with nulls last", () => {
    render(<DataTable columns={cols} rows={rows} rowKey={(r) => r.id} />);
    const first = () => within(screen.getAllByTestId("data-row")[0]).getAllByRole("cell")[0].textContent;
    fireEvent.click(screen.getByTestId("sort-v"));
    expect(first()).toBe("Bravo");
    fireEvent.click(screen.getByTestId("sort-v"));
    expect(first()).toBe("Alpha");
  });

  it("hands sorting to the server when onSortChange is given and renders a totals footer", () => {
    const onSort = vi.fn();
    render(<DataTable columns={cols} rows={rows} rowKey={(r) => r.id} sort={{ key: "v", dir: "desc" }} onSortChange={onSort} footer />);
    expect(within(screen.getAllByTestId("data-row")[0]).getAllByRole("cell")[0]).toHaveTextContent("Alpha"); // shown as given
    fireEvent.click(screen.getByTestId("sort-v"));
    expect(onSort).toHaveBeenCalledWith({ key: "v", dir: "asc" });
    fireEvent.click(screen.getByTestId("sort-n"));
    expect(onSort).toHaveBeenLastCalledWith({ key: "n", dir: "desc" });
    expect(screen.getByTestId("data-table-totals")).toHaveTextContent("Totals$13");
  });

  it("shows an empty state", () => {
    render(<DataTable columns={cols} rows={[] as typeof rows} rowKey={(r) => r.id} />);
    expect(screen.getByTestId("empty-state")).toBeInTheDocument();
  });
});

describe("Pagination", () => {
  it("shows the range and pages", () => {
    const onPage = vi.fn();
    const onSize = vi.fn();
    render(<Pagination page={2} pageSize={50} total={1234} onPage={onPage} onPageSize={onSize} />);
    expect(screen.getByTestId("pagination-range")).toHaveTextContent("51–100 of 1,234");
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(onPage).toHaveBeenCalledWith(3);
    fireEvent.change(screen.getByLabelText("Page size"), { target: { value: "250" } });
    expect(onSize).toHaveBeenCalledWith(250);
  });
});

describe("ConfirmModal", () => {
  it("requires the minimum reason, submits it trimmed and shows a server error inline", async () => {
    const onConfirm = vi.fn();
    const { rerender } = render(<ConfirmModal open title="Revoke" minReason={5} confirmLabel="Revoke admin" onCancel={() => {}} onConfirm={onConfirm} />);
    const submit = screen.getByTestId("confirm-modal-submit");
    fireEvent.change(screen.getByLabelText("Reason (required)"), { target: { value: "no" } });
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Reason (required)"), { target: { value: "  left the team  " } });
    expect(submit).toBeEnabled();
    await act(async () => { fireEvent.click(submit); });
    expect(onConfirm).toHaveBeenCalledWith("left the team");
    rerender(<ConfirmModal open title="Revoke" minReason={5} confirmLabel="Revoke admin" error="Conflict: the last admin cannot be removed" onCancel={() => {}} onConfirm={onConfirm} />);
    expect(screen.getByTestId("confirm-modal-error")).toHaveTextContent("last admin");
  });

  it("closes on Escape", () => {
    const cancel = vi.fn();
    render(<ConfirmModal open title="x" confirmLabel="ok" onCancel={cancel} onConfirm={() => {}} />);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(cancel).toHaveBeenCalled();
  });
});

describe("visuals", () => {
  it("FlowDiagram draws nodes, labelled groups, edges with riding dots", () => {
    const { container } = render(<FlowDiagram width={600} height={200}
      nodes={[{ id: "a", x: 0, y: 0, title: "JDE APAC", step: 1 }, { id: "b", x: 300, y: 0, title: "Bronze" }]}
      edges={[{ from: "a", to: "b", label: "daily extract", dots: 2 }, { from: "a", to: "zzz" }]}
      groups={[{ x: 0, y: 0, w: 200, h: 100, label: "JD Edwards E1", color: "orange" }]} />);
    expect(screen.getAllByTestId("flow-node")).toHaveLength(2);
    expect(screen.getAllByTestId("flow-edge")).toHaveLength(1);
    expect(screen.getByTestId("flow-group")).toHaveTextContent("JD Edwards E1");
    expect(container.querySelectorAll("animateMotion")).toHaveLength(2);
  });

  it("StatusGrid colours OK / carried forward / missing and reports clicks", () => {
    const click = vi.fn();
    render(<StatusGrid onCellClick={click} cells={[
      { x: "2026-11-20", y: "JDE_AMER", status: "OK", title: "ok" },
      { x: "2026-11-21", y: "JDE_AMER", status: "CARRIED_FORWARD", title: "21 Nov · JDE AMER: carried forward · effective extract 20 Nov 2026" },
    ]} />);
    const cells = screen.getAllByTestId("grid-cell");
    expect(cells.map((c) => c.getAttribute("data-status"))).toEqual(["OK", "CARRIED_FORWARD"]);
    expect(cells[1]).toHaveAttribute("title", expect.stringContaining("effective extract 20 Nov 2026"));
    fireEvent.click(cells[1]);
    expect(click).toHaveBeenCalledWith(expect.objectContaining({ x: "2026-11-21", status: "CARRIED_FORWARD" }));
  });

  it("BarList / SplitBar / MultiSparkline / StatusChip / KpiTile render accessibly", () => {
    render(<MemoryRouter>
      <BarList data={[{ key: "BLOCKED", label: "Blocked", value: 2, valueText: "$2.0M" }]} />
      <SplitBar label="Holding" parts={[{ key: "a", label: "Consignment", value: 1, valueText: "$1M", color: "red" }, { key: "b", label: "Internal", value: 3, valueText: "$3M", color: "blue" }]} />
      <MultiSparkline label="trend" series={[{ key: "x", label: "On hand", color: "red", values: [1, 2, 3] }]} />
      <StatusChip status="CARRIED_FORWARD" /><StatusChip status="FAIL" /><StatusChip status="PASS" />
      <KpiTile label="Nettable" value="$192.5M" definition="Counts as supply" to="/overview" />
    </MemoryRouter>);
    expect(screen.getByTestId("bar-list-item")).toHaveTextContent("$2.0M");
    expect(screen.getByRole("img", { name: /Holding: Consignment \$1M, Internal \$3M/ })).toBeInTheDocument();
    expect(screen.getByText("(75%)")).toBeInTheDocument();
    expect(screen.getByTestId("multi-sparkline")).toBeInTheDocument();
    expect(screen.getAllByTestId("status-chip").map((c) => c.getAttribute("data-tone"))).toEqual(["warning", "danger", "success"]);
    expect(screen.getByTestId("kpi-value")).toHaveTextContent("$192.5M");
    expect(screen.getByRole("link", { name: "Nettable" })).toHaveAttribute("href", "/overview");
    fireEvent.mouseEnter(screen.getByRole("button", { name: "Definition of Nettable" }).parentElement!);
    expect(screen.getByTestId("kpi-definition")).toHaveTextContent("Counts as supply");
  });
});

describe("ErrorState / ErrorBoundary", () => {
  it("retries and contains a throwing child", () => {
    const retry = vi.fn();
    render(<ErrorState error={new Error("backend unreachable")} onRetry={retry} />);
    fireEvent.click(screen.getByRole("button", { name: /Retry/ }));
    expect(retry).toHaveBeenCalledOnce();
    const quiet = console.error;
    console.error = () => {};
    const Boom = () => { throw new Error("kaboom"); };
    const { rerender } = render(<ErrorBoundary resetKey="/a" label="Snapshot Explorer"><Boom /></ErrorBoundary>);
    expect(screen.getByTestId("error-boundary")).toHaveTextContent("Snapshot Explorer hit an unexpected error");
    rerender(<ErrorBoundary resetKey="/b" label="Snapshot Explorer"><span>fine</span></ErrorBoundary>);
    expect(screen.getByText("fine")).toBeInTheDocument();
    console.error = quiet;
  });
});

import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CREATED_REQUEST, IMPACT, ME_USER, PENDING, REQUESTS, RULES, RULES_HISTORY, RULES_UNAVAILABLE } from "../../test/fixtures/api";
import { renderApp, SLOW } from "../../test/render";
import { requestFrom } from "./ProposeModal";

const FX = { "/api/rules": RULES, "/api/rules/history": RULES_HISTORY, "/api/rules/requests": REQUESTS };

describe("Nettable Rules", () => {
  it("shows a matrix per ERP (statuses × holding types), the rule version and the governed-store pill", async () => {
    renderApp("/rules", FX);
    await screen.findByTestId("rule-matrix-SAP_S4", {}, SLOW);
    for (const e of ["JDE_APAC", "JDE_AMER", "JDE_EMEA", "ORA_INTL", "ORA_AMER"]) expect(screen.getByTestId(`rule-matrix-${e}`)).toBeInTheDocument();
    expect(screen.getByTestId("rule-version-badge")).toHaveTextContent("rule version 2");
    expect(screen.getByTestId("store-pill")).toHaveAttribute("data-available", "true");
    expect(screen.getByTestId("rules-banner")).toHaveTextContent("Changes apply from the next snapshot; past snapshots are never re-stated.");
    const sapTransit = screen.getByTestId("rule-cell-SAP_S4-INTERNAL-IN_TRANSIT");
    expect(sapTransit).toHaveAttribute("data-nettable", "true");
    expect(screen.getByTestId("rule-cell-SAP_S4-CUSTOMER_CONSIGNMENT-IN_TRANSIT")).toHaveAttribute("data-nettable", "false");
    const rows = within(screen.getByTestId("rule-matrix-JDE_APAC")).getAllByRole("row").slice(1).map((r) => within(r).getByRole("rowheader").textContent);
    expect(rows[0]).toBe("Expired lot");
    expect(rows[8]).toBe("Available (unrestricted)");
    fireEvent.mouseEnter(sapTransit.parentElement!);
    expect(screen.getByTestId("rule-rationale")).toHaveTextContent("Plant-to-plant transfers");
    expect(await screen.findAllByTestId("version")).toHaveLength(2);
    expect(screen.getAllByTestId("log-row")).toHaveLength(2);
  });

  it("propose: reason ≥ 10 characters → POST → the created request's impact preview", async () => {
    const r = renderApp("/rules", { ...FX, "POST /api/rules/requests": { __status: 201, __body: { request: CREATED_REQUEST } } });
    fireEvent.click(await screen.findByTestId("rule-cell-ORA_INTL-INTERNAL-BLOCKED", {}, SLOW));
    const modal = await screen.findByTestId("propose-modal");
    expect(within(modal).getByTestId("propose-change")).toHaveTextContent("Oracle International");
    expect(within(modal).getByTestId("propose-change")).toHaveTextContent("not nettable");
    const submit = within(modal).getByTestId("propose-submit");
    fireEvent.change(within(modal).getByTestId("propose-reason"), { target: { value: "too short" } });
    expect(submit).toBeDisabled();
    fireEvent.change(within(modal).getByTestId("propose-reason"), { target: { value: "Quarantine of the hip-stem family is released in 9 days." } });
    await act(async () => { fireEvent.click(submit); });
    const result = await within(modal).findByTestId("propose-result");
    expect(r.last("/api/rules/requests", "POST")!.body).toEqual({
      source_system: "ORA_INTL", holding_type: "INTERNAL", stock_status: "BLOCKED", proposed_is_nettable: true, reason: "Quarantine of the hip-stem family is released in 9 days.",
    });
    expect(within(result).getByTestId("impact-delta-value")).toHaveTextContent("+$4.9M");
    expect(within(result).getByTestId("impact-by-category")).toHaveTextContent("FG");
    expect(screen.getByRole("heading", { name: "Request #8 submitted" })).toBeInTheDocument();
    await waitFor(() => expect(r.calls.filter((c) => c.path === "/api/rules").length).toBeGreaterThan(1)); // list reloaded
  });

  it("propose: a 409 (identical pending request) is shown inline", async () => {
    renderApp("/rules", { ...FX, "POST /api/rules/requests": { __status: 409, __body: { error: { code: "DUPLICATE_PENDING", message: "an identical request is already pending (#7)" } } } });
    fireEvent.click(await screen.findByTestId("rule-cell-JDE_APAC-INTERNAL-QUALITY_INSPECTION", {}, SLOW));
    fireEvent.change(screen.getByTestId("propose-reason"), { target: { value: "Inbound RM is released within days." } });
    await act(async () => { fireEvent.click(screen.getByTestId("propose-submit")); });
    expect(await screen.findByTestId("propose-error")).toHaveTextContent("Conflict (DUPLICATE_PENDING): an identical request is already pending (#7)");
  });

  it("non-admins see no Approve / Reject, but can withdraw their own request", async () => {
    const r = renderApp("/rules", { ...FX, "/api/me": ME_USER, "POST /api/rules/requests/7/withdraw": { request: { ...PENDING, status: "WITHDRAWN" } } });
    const req = await screen.findByTestId("pending-request", {}, SLOW);
    expect(within(req).queryByTestId("request-approve")).not.toBeInTheDocument();
    expect(within(req).queryByTestId("request-reject")).not.toBeInTheDocument();
    expect(screen.getByTestId("admin-only-note")).toBeInTheDocument();
    expect(within(req).getByTestId("impact")).toHaveTextContent("+$6.4M"); // impact_json from the stored request
    fireEvent.click(within(req).getByTestId("request-withdraw"));
    await waitFor(() => expect(r.last("/api/rules/requests/7/withdraw", "POST")).toBeDefined());
    expect(await screen.findByTestId("rules-notice")).toHaveTextContent("Request #7 withdrawn.");
    expect(screen.queryByTestId("refresh-open")).not.toBeInTheDocument();
  });

  it("approve: comment required; a 409 STALE is shown inline and the list refreshes", async () => {
    const r = renderApp("/rules", { ...FX, "POST /api/rules/requests/7/approve": { __status: 409, __body: { error: { code: "STALE", message: "rules changed since the request was made (base v2, current v3) — the request is now STALE" } } } });
    const req = await screen.findByTestId("pending-request", {}, SLOW);
    expect(within(req).queryByTestId("request-withdraw")).not.toBeInTheDocument(); // admin is not the requester
    fireEvent.click(within(req).getByTestId("request-approve"));
    const modal = await screen.findByTestId("decision-modal");
    expect(within(modal).getByTestId("decision-modal-submit")).toBeDisabled();
    fireEvent.change(within(modal).getByLabelText("Comment (required)"), { target: { value: "Matches the QI release SLA" } });
    const before = r.calls.filter((c) => c.path === "/api/rules").length;
    await act(async () => { fireEvent.click(within(modal).getByTestId("decision-modal-submit")); });
    expect(await within(modal).findByTestId("decision-modal-error")).toHaveTextContent("Conflict (STALE): rules changed since the request was made");
    expect(r.last("/api/rules/requests/7/approve", "POST")!.body).toEqual({ comment: "Matches the QI release SLA" });
    await waitFor(() => expect(r.calls.filter((c) => c.path === "/api/rules").length).toBeGreaterThan(before));
  });

  it("approve: success announces the new rule version; reject 403 is shown inline", async () => {
    renderApp("/rules", {
      ...FX,
      "POST /api/rules/requests/7/approve": { request: { ...PENDING, status: "APPROVED", resulting_rule_version: 3 }, rule_version: 3 },
      "POST /api/rules/requests/7/reject": { __status: 403, __body: { error: { code: "SECOND_APPROVER_REQUIRED", message: "the requester cannot decide their own request" } } },
      "GET /api/rules/requests/7/preview": { impact: { ...IMPACT, delta_nettable_value_usd: 6_550_000 } },
    });
    const req = await screen.findByTestId("pending-request", {}, SLOW);
    fireEvent.click(within(req).getByTestId("request-preview"));
    await waitFor(() => expect(within(req).getByTestId("impact-delta-value")).toHaveTextContent("+$6.5M"));
    fireEvent.click(within(req).getByTestId("request-reject"));
    let modal = await screen.findByTestId("decision-modal");
    fireEvent.change(within(modal).getByLabelText("Comment (required)"), { target: { value: "no" } });
    await act(async () => { fireEvent.click(within(modal).getByTestId("decision-modal-submit")); });
    expect(await within(modal).findByTestId("decision-modal-error")).toHaveTextContent("Not allowed (SECOND_APPROVER_REQUIRED)");
    fireEvent.click(within(modal).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByTestId("decision-modal")).not.toBeInTheDocument(), SLOW);
    fireEvent.click(within(req).getByTestId("request-approve"));
    modal = await screen.findByTestId("decision-modal");
    fireEvent.change(within(modal).getByLabelText("Comment (required)"), { target: { value: "Agreed with supply planning" } });
    await act(async () => { fireEvent.click(within(modal).getByTestId("decision-modal-submit")); });
    expect(await screen.findByTestId("rules-notice")).toHaveTextContent("Request #7 approved — rule version 3. It applies from the next snapshot");
  });

  it("store unavailable: amber banner, read-only matrix, no decisions or re-snapshot", async () => {
    renderApp("/rules", { ...FX, "/api/rules": RULES_UNAVAILABLE });
    expect(await screen.findByTestId("store-unavailable", {}, SLOW)).toHaveTextContent("read-only");
    expect(screen.getByTestId("store-pill")).toHaveAttribute("data-available", "false");
    expect(screen.getByTestId("rule-cell-ORA_INTL-INTERNAL-BLOCKED")).toBeDisabled();
    expect(screen.queryByTestId("refresh-open")).not.toBeInTheDocument();
  });

  it("admin re-snapshot of the latest date: reason required, shows the run link", async () => {
    const r = renderApp("/rules", { ...FX, "POST /api/admin/refresh": { __status: 202, __body: { run_id: 9100, run_url: "https://workspace.example.org/jobs/123/runs/9100" } } });
    fireEvent.click(await screen.findByTestId("refresh-open", {}, SLOW));
    const modal = await screen.findByTestId("refresh-modal");
    fireEvent.change(within(modal).getByLabelText("Reason (required)"), { target: { value: "Apply rule v3 to today" } });
    await act(async () => { fireEvent.click(within(modal).getByTestId("refresh-modal-submit")); });
    const run = await screen.findByTestId("refresh-run");
    expect(r.last("/api/admin/refresh", "POST")!.body).toEqual({ snapshot_date: "2026-12-09", reason: "Apply rule v3 to today" });
    expect(within(run).getByRole("link", { name: /open run/ })).toHaveAttribute("href", "https://workspace.example.org/jobs/123/runs/9100");
  });

  it("request log filters by status on the server", async () => {
    const r = renderApp("/rules", FX);
    await screen.findByTestId("request-log", {}, SLOW);
    fireEvent.click(within(screen.getByTestId("request-log")).getByRole("radio", { name: "Approved" }));
    await waitFor(() => expect(r.last("/api/rules/requests")!.query.get("status")).toBe("APPROVED"));
  });

  it("requestFrom accepts the request bare or wrapped", () => {
    expect(requestFrom(CREATED_REQUEST)?.request_id).toBe(8);
    expect(requestFrom({ request: { ...CREATED_REQUEST, impact: undefined }, impact: IMPACT })?.impact?.affected_items).toBe(188);
    expect(requestFrom(null)).toBeNull();
  });
});

import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ADMINS, AUDIT, ME_USER, RUNS, WORKSPACE_USERS } from "../../test/fixtures/api";
import { renderApp, SLOW } from "../../test/render";

const FX = { "/api/admin/admins": ADMINS, "/api/admin/runs": RUNS, "/api/admin/audit": AUDIT, "/api/admin/workspace-users": WORKSPACE_USERS };

describe("Admin", () => {
  it("non-admins get a polite 'Admins only' page and no admin reads", async () => {
    const r = renderApp("/admin", { ...FX, "/api/me": ME_USER });
    expect(await screen.findByText("Admins only", {}, SLOW)).toBeInTheDocument();
    expect(screen.getByTestId("empty-state")).toHaveTextContent(ME_USER.email);
    expect(r.calls.some((c) => c.path.startsWith("/api/admin/"))).toBe(false);
  });

  it("lists admins with their source; the deployer cannot be removed", async () => {
    renderApp("/admin", FX);
    const rows = await screen.findAllByTestId("admin-row", {}, SLOW);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("deployer");
    expect(within(rows[0]).getByTestId("admin-locked")).toHaveTextContent("The deployer is always an admin");
    expect(within(rows[1]).getByTestId("admin-revoke")).toBeInTheDocument();
    expect(await screen.findByTestId("runs-table")).toHaveTextContent("9001");
    expect(within(screen.getByTestId("runs-table")).getAllByRole("link")[0]).toHaveAttribute("target", "_blank");
    expect(await screen.findByTestId("audit-table")).toHaveTextContent("rule.request");
  });

  it("grant: search-as-you-type workspace users (debounced), pick one, reason required", async () => {
    const r = renderApp("/admin", { ...FX, "POST /api/admin/admins": { __status: 201, __body: { email: "ops.analyst@example.org" } } });
    const box = await screen.findByTestId("user-combobox", {}, SLOW);
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "op" } });
    fireEvent.change(box, { target: { value: "ops" } });
    const opt = await screen.findByTestId("user-option", {}, SLOW);
    const lookups = r.calls.filter((c) => c.path === "/api/admin/workspace-users");
    expect(lookups).toHaveLength(1); // one request after the 300 ms pause, not one per keystroke
    expect(lookups[0].query.get("q")).toBe("ops");
    fireEvent.mouseDown(opt);
    expect(box).toHaveValue("ops.analyst@example.org");
    const submit = screen.getByTestId("grant-submit");
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByTestId("grant-reason"), { target: { value: "Covers EMEA approvals" } });
    await act(async () => { fireEvent.click(submit); });
    await waitFor(() => expect(r.last("/api/admin/admins", "POST")!.body).toEqual({ email: "ops.analyst@example.org", reason: "Covers EMEA approvals" }));
    expect(await screen.findByTestId("admin-notice")).toHaveTextContent("ops.analyst@example.org is now an app admin.");
  });

  it("any email is allowed, with a 'not a workspace user yet' warning", async () => {
    renderApp("/admin", { ...FX, "/api/admin/workspace-users": { users: [], source: "scim" } });
    const box = await screen.findByTestId("user-combobox", {}, SLOW);
    fireEvent.change(box, { target: { value: "new.partner@example.net" } });
    expect(await screen.findByTestId("not-workspace-user", {}, SLOW)).toHaveTextContent("Not a workspace user yet");
    fireEvent.change(screen.getByTestId("grant-reason"), { target: { value: "External auditor" } });
    expect(screen.getByTestId("grant-submit")).toBeEnabled();
  });

  it("revoke needs a reason; the server's 409 (last admin) is shown inline", async () => {
    const r = renderApp("/admin", { ...FX, "DELETE /api/admin/admins/*": { __status: 409, __body: { error: { code: "LAST_ADMIN", message: "cannot remove the last admin" } } } });
    const rows = await screen.findAllByTestId("admin-row", {}, SLOW);
    fireEvent.click(within(rows[1]).getByTestId("admin-revoke"));
    const modal = await screen.findByTestId("revoke-modal");
    fireEvent.change(within(modal).getByLabelText("Reason (required)"), { target: { value: "Moved to another team" } });
    await act(async () => { fireEvent.click(within(modal).getByTestId("revoke-modal-submit")); });
    expect(await within(modal).findByTestId("revoke-modal-error")).toHaveTextContent("Conflict (LAST_ADMIN): cannot remove the last admin");
    const call = r.last("/api/admin/admins/quality.owner%40example.org", "DELETE")!;
    expect(call.body).toEqual({ reason: "Moved to another team" });
  });
});

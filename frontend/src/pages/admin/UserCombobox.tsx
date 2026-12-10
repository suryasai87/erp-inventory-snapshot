import { TriangleAlert, UserRound } from "lucide-react";
import { KeyboardEvent, useId, useState } from "react";
import { useApi, useDebounced } from "../../hooks/useApi";
import { withQuery } from "../../lib/api";
import type { WorkspaceUsers } from "../../lib/types";

export const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * Search-as-you-type workspace users (SCIM via the app, 300 ms debounce). Any email may be entered; when it is not a
 * known workspace user the field warns "not a workspace user yet" (granting still works).
 */
export function UserCombobox({ value, onChange }: { value: string; onChange: (email: string) => void }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const q = useDebounced(value.trim(), 300);
  const res = useApi<WorkspaceUsers>(q.length >= 2 ? withQuery("/admin/workspace-users", { q }) : null);
  const users = q.length >= 2 ? res.data?.users ?? [] : [];
  const exact = users.some((u) => u.userName.toLowerCase() === value.trim().toLowerCase());
  const valid = EMAIL_RE.test(value.trim());
  const warn = valid && !res.loading && q === value.trim() && res.data?.source === "scim" && !exact;
  const pick = (email: string) => { onChange(email); setOpen(false); setActive(-1); };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (!users.length) return;
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setActive((a) => Math.min(users.length - 1, a + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
    else if (e.key === "Enter" && open && active >= 0) { e.preventDefault(); pick(users[active].userName); }
    else if (e.key === "Escape") setOpen(false);
  };
  return (
    <div className="relative">
      <label htmlFor={id} className="mb-1 block text-ui-2xs font-bold uppercase tracking-wide text-muted-foreground">User email</label>
      <input id={id} type="email" name="email" autoComplete="off" value={value} placeholder="name@company.com — search workspace users"
        role="combobox" aria-expanded={open && users.length > 0} aria-controls={`${id}-list`} aria-autocomplete="list"
        aria-activedescendant={active >= 0 ? `${id}-opt-${active}` : undefined}
        onChange={(e) => { onChange(e.target.value); setOpen(true); setActive(-1); }} onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 120)} onKeyDown={onKey}
        data-testid="user-combobox" className="h-9 w-full rounded-lg border border-input bg-background/60 px-2.5 text-ui-sm outline-none focus:border-ring" />
      {open && users.length > 0 && (
        <ul id={`${id}-list`} role="listbox" data-testid="user-options" className="absolute z-20 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-border bg-popover py-1 shadow-2xl">
          {users.map((u, i) => (
            <li key={u.userName} id={`${id}-opt-${i}`} role="option" aria-selected={i === active} data-testid="user-option"
              onMouseDown={(e) => { e.preventDefault(); pick(u.userName); }}
              className={`flex cursor-pointer items-center gap-2 px-3 py-1.5 text-ui-sm ${i === active ? "bg-accent" : "hover:bg-accent/70"}`}>
              <UserRound size={14} className="text-muted-foreground" />
              <span className="min-w-0"><span className="block truncate font-medium">{u.displayName || u.userName}</span><span className="block truncate font-mono text-ui-2xs text-muted-foreground">{u.userName}</span></span>
            </li>
          ))}
        </ul>
      )}
      {warn && <p className="mt-1 inline-flex items-center gap-1 text-ui-xs text-warning" data-testid="not-workspace-user"><TriangleAlert size={12} /> Not a workspace user yet — they can be granted now and will be admin once they sign in.</p>}
      {res.data?.source === "none" && q.length >= 2 && <p className="mt-1 text-ui-xs text-muted-foreground" data-testid="scim-unavailable">Workspace user lookup is unavailable{res.data.reason ? ` (${res.data.reason})` : ""} — any email can still be granted.</p>}
    </div>
  );
}

import { Menu, Moon, Sun, UserRound } from "lucide-react";
import { Link } from "react-router-dom";
import { useAppState } from "../context/AppState";
import { DatePicker } from "./DatePicker";
import { LogoMark } from "./Logo";

/** Fixed top bar: brand, enterprise chip, global snapshot-date picker, theme, signed-in user. */
export function Navbar({ onMenu }: { onMenu: () => void }) {
  const { theme, toggleTheme, me } = useAppState();
  const initials = me?.email ? me.email.split("@")[0].split(/[._-]/).filter(Boolean).slice(0, 2).map((s) => s[0]!.toUpperCase()).join("") : "";
  return (
    <header className="fixed inset-x-0 top-0 z-30 flex h-14 items-center gap-3 border-b border-border bg-background/85 px-3 backdrop-blur-md md:px-4" data-testid="navbar">
      <button type="button" onClick={onMenu} className="rounded-md p-1.5 hover:bg-accent md:hidden" aria-label="Open navigation"><Menu size={18} /></button>
      <Link to="/" className="flex min-w-0 items-center gap-2.5" aria-label="Multi-ERP Inventory Snapshot — How It Works">
        <LogoMark />
        <span className="hidden truncate text-ui-md font-extrabold tracking-tight sm:inline">Multi-ERP Inventory Snapshot</span>
      </Link>
      <span className="hidden whitespace-nowrap rounded-full border border-warning/40 bg-warning/10 px-2.5 py-0.5 text-ui-2xs font-bold text-warning xl:inline"
        title="Customer-neutral synthetic enterprise — no real company, hospital, item or person names.">
        Orthova Medical (synthetic)
      </span>

      <div className="ml-auto flex items-center gap-2">
        <DatePicker />
        <button type="button" onClick={toggleTheme} className="grid h-8 w-8 place-items-center rounded-lg border border-border hover:bg-accent"
          aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"} data-testid="theme-toggle">
          {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
        </button>
        {me ? (
          <span className="flex items-center gap-2 rounded-full border border-border bg-card/70 py-0.5 pl-0.5 pr-2.5" data-testid="user-chip"
            title={`${me.email}${me.is_admin ? ` · app admin (${me.admin_source ?? "granted"})` : ""}`}>
            <span className="grid h-7 w-7 place-items-center rounded-full bg-primary/20 text-ui-2xs font-bold text-primary">{initials || <UserRound size={14} />}</span>
            <span className="hidden max-w-[180px] truncate text-ui-xs font-medium 2xl:inline">{me.email}</span>
            {me.is_admin && <span className="rounded bg-primary/15 px-1.5 text-ui-2xs font-bold text-primary">admin</span>}
          </span>
        ) : (
          <span className="grid h-8 w-8 place-items-center rounded-full border border-border text-muted-foreground" title="Signed-in user unavailable"><UserRound size={15} /></span>
        )}
      </div>
    </header>
  );
}

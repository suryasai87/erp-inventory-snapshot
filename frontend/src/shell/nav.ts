import type { LucideIcon } from "lucide-react";
import { Boxes, Building2, LayoutDashboard, Scale, ShieldCheck, Table2, UserCog, Waypoints, Workflow } from "lucide-react";

export interface NavItem {
  path: string;
  label: string;
  icon: LucideIcon;
  /** Which global filter chips apply on this page (the date picker always applies). */
  filters?: { erp?: boolean; category?: boolean };
  /** Shown only to app admins (/api/me.is_admin). */
  adminOnly?: boolean;
}
export interface NavSection {
  id: string;
  label: string;
  items: NavItem[];
}

/** Sidebar sections — How It Works is first and the index route. */
export const NAV: NavSection[] = [
  { id: "start", label: "Start", items: [
    { path: "/", label: "How It Works", icon: Workflow },
  ] },
  { id: "inventory", label: "Inventory", items: [
    { path: "/overview", label: "Inventory Overview", icon: LayoutDashboard, filters: { erp: true, category: true } },
    { path: "/snapshot", label: "Snapshot Explorer", icon: Table2 },
    { path: "/customers", label: "Customers", icon: Building2, filters: { erp: true } },
    { path: "/items", label: "Items", icon: Boxes, filters: { erp: true, category: true } },
  ] },
  { id: "trust", label: "Trust & governance", items: [
    { path: "/quality", label: "Data Quality", icon: ShieldCheck, filters: { erp: true } },
    { path: "/rules", label: "Nettable Rules", icon: Scale, filters: { erp: true } },
  ] },
  { id: "platform", label: "Platform", items: [
    { path: "/data-model", label: "Data Model", icon: Waypoints },
    { path: "/admin", label: "Admin", icon: UserCog, adminOnly: true },
  ] },
];

export const ALL_ITEMS: NavItem[] = NAV.flatMap((s) => s.items);

export function isActive(itemPath: string, pathname: string): boolean {
  if (itemPath === "/") return pathname === "/";
  return pathname === itemPath || pathname.startsWith(`${itemPath}/`);
}

/** The nav item a pathname belongs to (detail routes map to their list page). */
export function itemFor(pathname: string): NavItem | undefined {
  return ALL_ITEMS.find((i) => i.path !== "/" && isActive(i.path, pathname)) ?? (pathname === "/" ? ALL_ITEMS[0] : undefined);
}

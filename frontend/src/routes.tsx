import { lazy } from "react";
import { RouteObject } from "react-router-dom";
import { Layout } from "./shell/Layout";

// Every page is a lazy chunk; Layout wraps each in an ErrorBoundary (reset on navigation) + Suspense.
const HowItWorks = lazy(() => import("./pages/how-it-works/HowItWorks"));
const Overview = lazy(() => import("./pages/overview/Overview"));
const SnapshotExplorer = lazy(() => import("./pages/snapshot/SnapshotExplorer"));
const Customers = lazy(() => import("./pages/customers/Customers"));
const Items = lazy(() => import("./pages/items/Items"));
const DataQuality = lazy(() => import("./pages/quality/DataQuality"));
const NettableRules = lazy(() => import("./pages/rules/NettableRules"));
const DataModel = lazy(() => import("./pages/data-model/DataModel"));
const Admin = lazy(() => import("./pages/admin/Admin"));
const NotFound = lazy(() => import("./pages/NotFound"));

export const PAGE_ROUTES: RouteObject[] = [
  { index: true, element: <HowItWorks /> },
  { path: "overview", element: <Overview /> },
  { path: "snapshot", element: <SnapshotExplorer /> },
  { path: "customers", element: <Customers /> },
  { path: "items", element: <Items /> },
  { path: "quality", element: <DataQuality /> },
  { path: "rules", element: <NettableRules /> },
  { path: "data-model", element: <DataModel /> },
  { path: "admin", element: <Admin /> },
  { path: "*", element: <NotFound /> },
];

export const ROUTES: RouteObject[] = [{ path: "/", element: <Layout />, children: PAGE_ROUTES }];

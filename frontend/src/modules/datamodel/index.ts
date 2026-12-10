// Public surface of the data-model explorer module (er-data-model skill). The page that mounts it is
// src/pages/data-model/DataModel.tsx; this module is a component, not a page.
export { ErExplorer } from "./ErExplorer";
export type { ErExplorerProps } from "./ErExplorer";
export { toErModel, humanize, inferPrimaryKey, parseEnd, laneOf, familyOf, ERP_FAMILIES, TABLE_LABELS } from "./adapter";
export { MEDALLION_LANES, PRODUCTS } from "./config";
export { layoutEr, focusOf, gridOf } from "./layout";
export type { ErLayout } from "./layout";
export { LEVELS, LEVEL_META } from "./types";
export type {
  ErArchEdge, ErArchNode, ErColumn, ErDomain, ErEnd, ErFocus, ErLane, ErLevel, ErModel, ErRelationship, ErTable,
} from "./types";

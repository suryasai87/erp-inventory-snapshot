// Multi-ERP Inventory Snapshot adapter: GET /api/data-model payload (contracts/api.md) → the generic ErModel.
//
//   {domains:[{id,label,tables}], tables:[{name,layer,schema,primary_key,columns:[{name,type,desc,pk,fk}],desc,serve}],
//    relationships:[{from_table,from_columns,to_table,to_columns,label}], architecture:{nodes,edges}}
//
// Tolerant by design: a partial payload still produces a model, with the missing parts derived client-side and
// flagged in `derived` so the UI can say so. Table references may be bare names, "schema.name" or
// "catalog.schema.name". Never throws.
import { fallbackLane, MEDALLION_LANES } from "./config";
import type {
  ErArchEdge, ErArchNode, ErColumn, ErDomain, ErEnd, ErFact, ErLane, ErModel, ErRelationship, ErTable,
} from "./types";

type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj => (v && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : {});
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const str = (v: unknown, d = ""): string => (typeof v === "string" ? v : typeof v === "number" && Number.isFinite(v) ? String(v) : d);
const num = (v: unknown): number | null => {
  if (typeof v === "number" && Number.isFinite(v)) return v;
  if (typeof v === "string" && v.trim() && Number.isFinite(Number(v))) return Number(v);
  return null;
};

const LANE_ORDER = MEDALLION_LANES.map((l) => l.id);

/** The three ERP platform families and the six instances they cover (contracts/SNAPSHOT_FACT_DESIGN.md §1). */
export const ERP_FAMILIES = [
  { id: "JDE_E1", label: "JD Edwards E1", prefix: "jde_", instances: ["JDE_APAC", "JDE_AMER", "JDE_EMEA"], note: "JDE APAC 9.2 · JD Edwards Americas 9.0 · JD Edwards EMEA 9.1" },
  { id: "ORACLE_EBS", label: "Oracle EBS", prefix: "ora_", instances: ["ORA_INTL", "ORA_AMER"], note: "Oracle INTL R12.2 · Oracle Americas R12.2" },
  { id: "SAP_S4", label: "SAP S/4HANA", prefix: "sap_", instances: ["SAP_S4"], note: "SAP S/4HANA 2023 · plants 1000–4000" },
] as const;

/** Bronze table → ERP platform family (the payload's `family` wins; else the table-name prefix). "ALL" = shared. */
export function familyOf(t: { name?: string; family?: unknown }): string {
  const f = str(t.family).toUpperCase();
  if (f) return f;
  const n = str(t.name).toLowerCase();
  return ERP_FAMILIES.find((x) => n.startsWith(x.prefix))?.id ?? "ALL";
}

/** Plain-language names for the tables people talk about (everything else is humanized). */
export const TABLE_LABELS: Record<string, string> = {
  fact_inventory_snapshot_daily: "Inventory snapshot fact (daily)",
  agg_inventory_daily: "Daily inventory rollup",
  inv_position_daily: "Atomic positions (daily)",
  inv_position_latest: "Latest positions (lot drill-down)",
  snapshot_load_audit: "Snapshot load audit",
  dq_check_result: "Data-quality check results",
  ref_nettable_rule: "Nettable rules (every version)",
  ref_source_system: "ERP source systems",
  ref_item_category_map: "Item category map (FG / RM / WIP)",
  ref_source_status_map: "Source status → stock status map",
  ref_fx_rate_daily: "FX rates to USD (daily)",
  ref_customer_xref: "Customer cross-reference (global id)",
  ref_item_xref: "Item cross-reference (global id)",
  dim_erp_source: "ERP source",
  dim_item: "Item",
  dim_customer: "Customer",
  dim_org: "Organization (plant / DC / consignment)",
  dim_stock_status: "Stock status",
  dim_date: "Calendar date",
  app_settings: "App settings (job and Lakebase ids)",
  nettable_rule: "Nettable rules (current, governed)",
  rule_version: "Rule versions",
  rule_change_request: "Rule change requests",
  app_admin: "App admins",
  audit_event: "Audit trail",
  extract_manifest: "Extract manifest (what landed)",
};

const FAMILY_SHORT: Record<string, string> = { JDE_E1: "JDE", ORACLE_EBS: "Oracle", SAP_S4: "SAP" };

export function humanize(name: string): string {
  const s = name.replace(/^(dim|fact|ref|agg)_/, "").replace(/_/g, " ").trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : name;
}

/** Label of a table: declared label → plain-language map → ERP object name + its description → humanized name. */
function labelOf(name: string, layer: string, desc: string, given: string): string {
  if (given) return given;
  if (TABLE_LABELS[name]) return TABLE_LABELS[name];
  const fam = familyOf({ name });
  if (fam !== "ALL" && (layer === "bronze" || laneOf("", layer) === "bronze")) {
    const obj = name.replace(/^(jde|ora|sap)_/, "").toUpperCase();
    const head = desc.split(/\s[—–-]\s|[.;(]/)[0].trim();
    return head && head.length <= 34 ? `${FAMILY_SHORT[fam]} ${obj} · ${head}` : `${FAMILY_SHORT[fam]} ${obj}`;
  }
  return humanize(name);
}

/** Lane of a table from its layer / schema. */
export function laneOf(schema: string, layer?: string): string {
  const l = `${layer || ""} ${schema}`.toLowerCase();
  if (l.includes("bronze")) return "bronze";
  if (l.includes("silver")) return "silver";
  if (l.includes("serving") || l.includes("synced")) return "serving";
  if (/lakebase|erpinv_app|\bapp\b/.test(l)) return "lakebase";
  if (l.includes("gold") || l.includes("metric")) return "gold";
  return (layer || schema.split("_")[0] || "other").toLowerCase();
}

/** `*_id` / `*_key` leading column → key (used only when the payload carries no `primary_key` at all). */
export function inferPrimaryKey(columns: { name: string }[]): string[] {
  const c = columns[0]?.name ?? "";
  return /^[a-z0-9_]*_(id|key)$/.test(c) ? [c] : [];
}

/** Resolve a table reference (bare name, schema.name, catalog.schema.name) against the known table ids. */
function resolver(tables: ErTable[]): (ref: string) => string | null {
  const ids = new Set(tables.map((t) => t.id));
  const byName = new Map<string, string[]>();
  for (const t of tables) byName.set(t.name, [...(byName.get(t.name) ?? []), t.id]);
  return (ref: string) => {
    const r = String(ref ?? "").trim();
    if (!r) return null;
    if (ids.has(r)) return r;
    const named = byName.get(r);
    if (named?.length === 1) return named[0];
    const tail = [...ids].filter((id) => r.endsWith(`.${id}`) || id.endsWith(`.${r}`));
    if (tail.length === 1) return tail[0];
    const last = r.split(".").pop()!;
    const byLast = byName.get(last);
    return byLast?.length === 1 ? byLast[0] : null;
  };
}

/** "schema.table.col" | "table.col" | "table.(a,b)" → end. */
export function parseEnd(s: string, resolve: (ref: string) => string | null): ErEnd | null {
  const raw = String(s ?? "").trim();
  const m = /^(.+)\.\(([^)]*)\)$/.exec(raw);
  let table: string;
  let columns: string[];
  if (m) {
    table = m[1];
    columns = m[2].split(",").map((c) => c.trim()).filter(Boolean);
  } else {
    const i = raw.lastIndexOf(".");
    if (i <= 0) return null;
    table = raw.slice(0, i);
    columns = [raw.slice(i + 1)];
  }
  const id = resolve(table);
  return id ? { table: id, columns } : null;
}

function toTable(o: Obj, derivedPk: { v: boolean }): ErTable | null {
  const name = str(o.name) || str(o.table);
  if (!name) return null;
  const layer = str(o.layer);
  const schema = str(o.schema) || layer || "default";
  const lane = laneOf(schema, layer);
  const id = `${schema}.${name.includes(".") ? name.split(".").pop() : name}`;
  const columns: ErColumn[] = arr(o.columns).map((c) => {
    const co = obj(c);
    return {
      name: str(co.name) || str(co.column), type: str(co.type) || str(co.data_type) || "?",
      comment: str(co.desc) || str(co.comment) || str(co.description),
      pk: co.pk === true || co.primary_key === true, nullable: typeof co.nullable === "boolean" ? co.nullable : null,
    };
  }).filter((c) => c.name);
  let pk = arr(o.primary_key).map(String).filter((c) => columns.some((x) => x.name === c));
  let pkSource: ErTable["pkSource"] = null;
  if (pk.length) pkSource = "declared";
  else if (columns.some((c) => c.pk)) { pk = columns.filter((c) => c.pk).map((c) => c.name); pkSource = "api"; }
  else if (!Array.isArray(o.primary_key)) { pk = inferPrimaryKey(columns); pkSource = pk.length ? "derived" : null; if (pk.length) derivedPk.v = true; }
  // a declared empty primary_key (bronze extracts) means "no key" — never guess one
  for (const c of columns) c.pk = pk.includes(c.name);
  const desc = str(o.desc) || str(o.comment) || str(o.description);
  const store: ErTable["store"] = lane === "serving" || lane === "lakebase" ? "lakebase" : "uc";
  const fullName = str(o.full_name) || (store === "lakebase" ? `${schema}.${name}` : `${str(o.catalog) || "{catalog}"}.${schema}.${name}`);
  return {
    id, name, label: labelOf(name, layer, desc, str(o.label)), schema, fullName, lane, domain: str(o.domain), store,
    comment: desc + (o.serve === true && lane === "gold" ? (desc ? " " : "") + "Served to Lakebase as a synced table." : ""),
    rowCount: num(o.row_count) ?? num(o.rows), primaryKey: pk, pkSource, producer: str(o.producer) || null, columns,
  };
}

/** Relationships from column-level `fk` strings ("table.col"), else by matching key names. */
function deriveRelationships(tables: ErTable[], raw: Obj[], resolve: (r: string) => string | null): ErRelationship[] {
  const out: ErRelationship[] = [];
  raw.forEach((o, i) => {
    const t = tables[i];
    if (!t) return;
    for (const c of arr(o.columns)) {
      const fk = str(obj(c).fk);
      if (!fk) continue;
      const to = parseEnd(fk, resolve);
      if (to && to.table !== t.id) out.push({ id: `drel-${out.length + 1}`, from: { table: t.id, columns: [str(obj(c).name)] }, to, label: str(obj(c).name), kind: "derived" });
    }
  });
  if (out.length) return out;
  const owners = new Map<string, ErTable[]>();
  for (const t of tables) if (t.primaryKey.length === 1) owners.set(t.primaryKey[0], [...(owners.get(t.primaryKey[0]) ?? []), t]);
  for (const t of tables) {
    for (const c of t.columns) {
      if (!/_(id|key)$/.test(c.name) || (t.primaryKey.length === 1 && t.primaryKey[0] === c.name)) continue;
      let cand = (owners.get(c.name) ?? []).filter((o) => o.id !== t.id);
      if (cand.length > 1) cand = cand.filter((o) => o.lane === t.lane);
      if (cand.length !== 1) continue;
      out.push({ id: `drel-${out.length + 1}`, from: { table: t.id, columns: [c.name] }, to: { table: cand[0].id, columns: [c.name] }, label: c.name, kind: "derived" });
    }
  }
  return out;
}

/** Default architecture when the payload carries none: the three ERP families outside, the lanes + the app inside. */
function deriveArchitecture(tables: ErTable[], lanes: ErLane[]): { nodes: ErArchNode[]; edges: ErArchEdge[] } {
  const inLane = (id: string) => tables.filter((t) => t.lane === id);
  const nodes: ErArchNode[] = [];
  ERP_FAMILIES.forEach((f, i) => {
    const targets = tables.filter((t) => t.lane === "bronze" && familyOf({ name: t.name }) === f.id).map((t) => t.id);
    nodes.push({
      id: f.id.toLowerCase(), label: f.label, sub: `${f.instances.length} instance${f.instances.length > 1 ? "s" : ""}`, kind: "external", zone: "outside",
      col: 0, row: i, lane: null, products: [], logo: null, mono: f.label.replace(/[^A-Z]/g, "").slice(0, 2) || f.label.slice(0, 2).toUpperCase(),
      summary: `System of record for ${f.note}. Extracted daily into bronze exactly as stored; the app never writes back.`,
      facts: [{ label: "Instances", value: f.instances.join(", ") }, { label: "Write-back", value: "never" }],
      items: [], tables: targets.length, rows: null, targets,
    });
  });
  const place: Record<string, [number, number]> = { bronze: [1, 0], silver: [2, 0], gold: [3, 0], serving: [4, 0], lakebase: [4, 1] };
  let extra = 5;
  for (const l of lanes) {
    const ts = inLane(l.id);
    const [col, row] = place[l.id] ?? [extra++, 0];
    const rows = ts.every((t) => t.rowCount !== null) ? ts.reduce((n, t) => n + (t.rowCount ?? 0), 0) : null;
    nodes.push({
      id: l.id, label: l.title, sub: l.tag, kind: l.id === "serving" || l.id === "lakebase" ? "store" : "layer", zone: "inside", col, row, lane: l.id,
      products: l.products, logo: null, mono: l.title.slice(0, 2).toUpperCase(), summary: l.meaning,
      facts: [{ label: "Tables", value: String(ts.length) }], items: [], tables: ts.length, rows, targets: [],
    });
  }
  nodes.push({
    id: "app", label: "This app", sub: "Databricks Apps", kind: "consumer", zone: "inside", col: Math.max(5, extra), row: 0, lane: null,
    products: ["databricks-apps"], logo: null, mono: "AP",
    summary: "Reads the served snapshot through one choke point (Lakebase → warehouse → shipped snapshot); writes only governed rules, admins and audit.",
    facts: [{ label: "Reads", value: "Lakebase serving" }, { label: "Writes", value: "Lakebase app schema" }], items: [], tables: null, rows: null, targets: [],
  });
  const has = new Set(nodes.map((n) => n.id));
  const pairs: [string, string, string, string][] = [
    ...ERP_FAMILIES.map((f) => [f.id.toLowerCase(), "bronze", "daily extract (read-only)", "read"] as [string, string, string, string]),
    ["bronze", "silver", "conform (decode)", "flow"], ["silver", "gold", "snapshot", "flow"],
    ["gold", has.has("serving") ? "serving" : "app", has.has("serving") ? "synced tables" : "warehouse reads", "publish"],
    ["serving", "app", "reads", "read"], ["app", "lakebase", "propose · approve", "write"], ["lakebase", "gold", "rules_sync", "flow"],
  ];
  const edges: ErArchEdge[] = pairs.filter(([a, b]) => has.has(a) && has.has(b)).map(([from, to, label, kind]) => ({ id: `darch-${from}-${to}`, from, to, label, kind }));
  return { nodes, edges };
}

/** Normalise the /api/data-model payload into the generic ErModel. */
export function toErModel(payload: unknown): ErModel {
  let p = obj(payload);
  if (!("tables" in p) && "data" in p) p = obj(p.data);
  const rawTables = arr(p.tables).map(obj);
  const derivedPk = { v: false };
  const seen = new Set<string>();
  const tables: ErTable[] = [];
  const rawKept: Obj[] = [];
  for (const o of rawTables) {
    const t = toTable(o, derivedPk);
    if (t && !seen.has(t.id)) { seen.add(t.id); tables.push(t); rawKept.push(o); }
  }
  const resolve = resolver(tables);
  const byId = new Map(tables.map((t) => [t.id, t]));

  const laneIds = [...new Set(tables.map((t) => t.lane))].sort((a, b) => {
    const ia = LANE_ORDER.indexOf(a), ib = LANE_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
  });
  const lanes: ErLane[] = laneIds.map((id) => {
    const base = MEDALLION_LANES.find((l) => l.id === id) ?? fallbackLane(id);
    const schema = tables.find((t) => t.lane === id)?.schema ?? "";
    return { ...base, storage: schema ? `${base.storage} · ${schema}` : base.storage };
  });

  // domains: declared by the payload, else one per layer
  let derivedDomains = false;
  let domains: ErDomain[] = [];
  const placed = new Set<string>();
  for (const d of arr(p.domains)) {
    const o = obj(d);
    const id = str(o.id) || str(o.name) || str(o.label);
    if (!id || domains.some((x) => x.id === id)) continue;
    const ts = arr(o.tables).map((r) => resolve(str(r))).filter((t): t is string => !!t && !placed.has(t));
    ts.forEach((t) => placed.add(t));
    domains.push({ id, name: str(o.label) || str(o.name) || id, summary: str(o.desc) || str(o.summary) || str(o.description), color: str(o.color) || undefined, tables: ts });
  }
  for (const t of tables) {
    if (placed.has(t.id)) continue;
    let d = domains.find((x) => x.id === t.domain);
    if (!d) {
      derivedDomains = true;
      const lane = lanes.find((l) => l.id === t.lane)!;
      const id = `layer:${t.lane}`;
      d = domains.find((x) => x.id === id);
      if (!d) { d = { id, name: lane.title, summary: lane.meaning, tables: [] }; domains.push(d); }
    }
    d.tables.push(t.id);
    placed.add(t.id);
  }
  domains = domains.filter((d) => d.tables.length > 0);
  for (const d of domains) for (const t of d.tables) byId.get(t)!.domain = d.id;

  // relationships: declared, else derived
  const cols = new Map(tables.map((t) => [t.id, new Set(t.columns.map((c) => c.name))]));
  const okEnd = (e: ErEnd | null): e is ErEnd => !!e && cols.has(e.table) && e.columns.length > 0 && e.columns.every((c) => cols.get(e.table)!.has(c));
  const declared = Array.isArray(p.relationships);
  let relationships: ErRelationship[] = arr(p.relationships).map((x, i): ErRelationship | null => {
    const o = obj(x);
    const end = (t: unknown, c: unknown, alt: unknown): ErEnd | null => {
      if (str(t)) {
        const id = resolve(str(t));
        const cs = Array.isArray(c) ? c.map(String) : str(c) ? [str(c)] : [];
        return id ? { table: id, columns: cs } : null;
      }
      return parseEnd(str(alt), resolve);
    };
    const from = end(o.from_table, o.from_columns, o.from);
    const to = end(o.to_table, o.to_columns, o.to);
    if (!okEnd(from) || !okEnd(to)) return null;
    return { id: str(o.id) || `rel-${i + 1}`, from, to, label: str(o.label), kind: str(o.kind) || "fk" };
  }).filter((r): r is ErRelationship => !!r);
  if (!declared) relationships = deriveRelationships(tables, rawKept, resolve);

  // architecture: declared, else the default ERP → medallion → Lakebase → app picture
  const a = obj(p.architecture);
  const rawNodes = arr(a.nodes);
  let nodes: ErArchNode[] = rawNodes.map((n, i): ErArchNode | null => {
    const o = obj(n);
    const id = str(o.id);
    if (!id) return null;
    const kind = (["external", "layer", "store", "service", "consumer"].includes(str(o.kind)) ? str(o.kind) : str(o.zone) === "outside" ? "external" : "service") as ErArchNode["kind"];
    const zone = str(o.zone) === "outside" || kind === "external" ? "outside" : "inside";
    const label = str(o.label) || id;
    const facts: ErFact[] = arr(o.facts).map((f) => ({ label: str(obj(f).label), value: str(obj(f).value) })).filter((f) => f.label && f.value);
    const lane = laneOf(str(o.lane), str(o.lane));
    return {
      id, label, sub: str(o.sub) || str(o.vendor) || str(o.platform), kind, zone,
      col: num(o.col) ?? (zone === "outside" ? 0 : i + 1), row: num(o.row) ?? (zone === "outside" ? i : 0),
      lane: str(o.lane) && laneIds.includes(lane) ? lane : null,
      products: arr(o.products).map(String), logo: str(o.logo) || null,
      mono: str(o.mono) || label.replace(/[^A-Za-z ]/g, "").split(/\s+/).map((w) => w[0] ?? "").join("").slice(0, 2).toUpperCase(),
      summary: str(o.summary) || str(o.desc), facts, items: arr(o.items).map((v) => str(v)).filter(Boolean),
      tables: num(o.tables), rows: num(o.rows),
      targets: arr(o.targets).map((t) => resolve(str(t))).filter((t): t is string => !!t),
    };
  }).filter((n): n is ErArchNode => !!n);
  const nodeIds = new Set(nodes.map((n) => n.id));
  let edges: ErArchEdge[] = arr(a.edges).map((e, i) => {
    const o = obj(e);
    return { id: str(o.id) || `arch-${i + 1}`, from: str(o.from), to: str(o.to), label: str(o.label), kind: str(o.kind) || "flow" };
  }).filter((e) => nodeIds.has(e.from) && nodeIds.has(e.to) && e.from !== e.to);
  const derivedArch = nodes.length === 0;
  if (derivedArch) ({ nodes, edges } = deriveArchitecture(tables, lanes));

  return {
    title: str(a.title) || "Multi-ERP Inventory Snapshot — data model, architecture to columns",
    boundary: str(a.boundary) || "Databricks",
    boundaryNote: str(a.boundary_note) || "The six ERPs stay outside and are never written to; Unity Catalog governs everything inside, Lakebase serves it.",
    tables, domains, relationships, lanes, architecture: { nodes, edges },
    derived: { domains: derivedDomains, relationships: !declared, architecture: derivedArch, primaryKeys: derivedPk.v },
    footnote: str(p.footnote) || "Orthova Medical (synthetic) — 100 % synthetic data · logical foreign keys are documented, not enforced",
  };
}

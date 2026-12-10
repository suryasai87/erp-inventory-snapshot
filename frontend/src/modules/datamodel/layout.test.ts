import { describe, expect, it } from "vitest";
import fixture from "../../test/fixtures/dataModel.json";
import { toErModel } from "./adapter";
import { DIMS, curve, endMarker, focusOf, gridOf, layoutEr, type Rect } from "./layout";
import { LEVELS } from "./types";

const model = toErModel(fixture);
const inside = (a: Rect, b: Rect) => a.x >= b.x - 0.5 && a.y >= b.y - 0.5 && a.x + a.w <= b.x + b.w + 0.5 && a.y + a.h <= b.y + b.h + 0.5;
const overlap = (a: Rect, b: Rect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const pairs = <T,>(xs: T[]) => xs.flatMap((a, i) => xs.slice(i + 1).map((b) => [a, b] as const));

describe("deterministic layout", () => {
  it("the same model always produces the identical drawing at every level", () => {
    for (const level of LEVELS) {
      const a = JSON.stringify(layoutEr(model, level));
      const b = JSON.stringify(layoutEr(toErModel(JSON.parse(JSON.stringify(fixture))), level));
      expect(a, level).toBe(b);
    }
    const arch = layoutEr(model, "architecture");
    const A = DIMS.arch;
    const x0 = A.extW + A.toBoundary + DIMS.boundaryPad + 8, y0 = DIMS.boundaryHeadH + 10;
    const at = (id: string) => arch.arch.find((b) => b.node.id === id)!;
    expect([at("bronze").x, at("bronze").y]).toEqual([x0, y0]);
    expect([at("gold").x, at("gold").y]).toEqual([x0 + 2 * (A.nodeW + A.gapX), y0]);
    expect(at("jde_e1").x).toBe(0);
  });

  it("one lanes × domain-columns grid whose lane spans never collide", () => {
    const g = gridOf(model);
    expect(g.lanes.map((l) => l.id)).toEqual(["bronze", "silver", "gold", "lakebase"]);
    expect(g.spans.get("erp_jde")).toEqual([0, 0]);
    expect(g.spans.get("conform")).toEqual([1, 2]); // silver positions + the gold latest-positions table
    expect(g.spans.get("governance")).toEqual([3, 3]);
    for (const [a, b] of pairs([...g.colOf.keys()])) {
      if (g.colOf.get(a) !== g.colOf.get(b)) continue;
      const [a0, a1] = g.spans.get(a)!, [b0, b1] = g.spans.get(b)!;
      expect(a0 <= b1 && b0 <= a1, `${a} and ${b} share a column`).toBe(false);
    }
  });
});

describe("levels", () => {
  it("domain boxes sit inside the boundary and never overlap; the ERPs feed from outside", () => {
    const L = layoutEr(model, "domain");
    expect(L.domains.map((d) => d.domain.id)).toEqual(model.domains.map((d) => d.id));
    for (const d of L.domains) expect(inside(d, L.boundary), d.domain.id).toBe(true);
    for (const [a, b] of pairs(L.domains)) expect(overlap(a, b), `${a.domain.id} vs ${b.domain.id}`).toBe(false);
    expect(L.externals.map((x) => x.node.id)).toEqual(["jde_e1", "oracle_ebs", "sap_s4"]);
    for (const x of L.externals) expect(overlap(x, L.boundary), x.node.id).toBe(false);
  });

  it("entities sit in their lane and their domain's column; every declared FK is drawn", () => {
    const D = layoutEr(model, "domain");
    for (const level of ["entity", "column"] as const) {
      const L = layoutEr(model, level);
      expect(L.tables).toHaveLength(model.tables.length);
      for (const t of L.tables) {
        const lane = L.lanes.find((l) => l.lane.id === t.table.lane)!;
        expect(inside(t, lane), `${level} ${t.table.id}`).toBe(true);
        expect(t.col).toBe(D.domains.find((d) => d.domain.id === t.table.domain)!.col);
      }
      for (const [a, b] of pairs(L.tables)) expect(overlap(a, b), `${level} ${a.table.id} vs ${b.table.id}`).toBe(false);
      const fk = L.edges.filter((e) => e.kind === "fk");
      expect(fk).toHaveLength(model.relationships.length);
      expect(fk.every((e) => e.markers.length === 2 && e.d.startsWith("M"))).toBe(true);
      expect(L.edges.filter((e) => e.kind === "external").every((e) => e.dashed)).toBe(true);
    }
    const C = layoutEr(model, "column");
    const fact = C.tables.find((t) => t.table.name === "fact_inventory_snapshot_daily")!;
    expect(fact.h).toBe(42 + fact.table.columns.length * 19 + 8);
  });

  it("architecture: systems of record outside, components inside, arrowed flows", () => {
    const L = layoutEr(model, "architecture");
    const out = L.arch.filter((b) => b.node.zone === "outside");
    for (const b of out) expect(b.x + b.w).toBeLessThan(L.boundary.x);
    for (const b of L.arch.filter((x) => x.node.zone === "inside")) expect(inside(b, L.boundary), b.node.id).toBe(true);
    for (const [a, b] of pairs(L.arch)) expect(overlap(a, b), `${a.node.id} vs ${b.node.id}`).toBe(false);
    expect(L.edges).toHaveLength(model.architecture.edges.length);
    expect(L.edges.every((e) => e.markers.length === 1)).toBe(true);
  });
});

describe("focus + geometry", () => {
  it("zoom targets: a lane's domains, a domain's entities, a table with its neighbours", () => {
    const D = layoutEr(model, "domain");
    const lane = focusOf(D, { lane: "gold" });
    expect(lane.keys!.has("l:gold") && lane.keys!.has("d:snapshot") && !lane.keys!.has("d:erp_sap")).toBe(true);
    const E = layoutEr(model, "entity");
    const dom = focusOf(E, { domain: "snapshot" });
    const snap = E.tables.filter((t) => t.table.domain === "snapshot");
    expect(snap).toHaveLength(2);
    for (const t of snap) { expect(dom.keys!.has(t.key)).toBe(true); expect(inside(t, dom.rect!)).toBe(true); }
    const C = layoutEr(model, "column");
    const f = focusOf(C, { domain: "snapshot", table: "erp_inv_gold.fact_inventory_snapshot_daily" });
    expect(f.keys!.has("t:erp_inv_gold.dim_item")).toBe(true);
    expect(focusOf(C, {})).toEqual({ keys: null, rect: null });
  });

  it("curves leave and enter perpendicular; markers tell one from many", () => {
    const c = curve({ x: 0, y: 0 }, "r", { x: 200, y: 100 }, "l");
    expect(c.p[1].y).toBe(0);
    expect(c.at(0)).toEqual({ x: 0, y: 0 });
    expect(endMarker({ x: 0, y: 0 }, "r", true).d.match(/M/g)).toHaveLength(3);
    expect(endMarker({ x: 0, y: 0 }, "r", false).d.match(/M/g)).toHaveLength(1);
  });
});

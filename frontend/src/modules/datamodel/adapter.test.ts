import { describe, expect, it } from "vitest";
import fixture from "../../test/fixtures/dataModel.json";
import { ERP_FAMILIES, familyOf, inferPrimaryKey, laneOf, parseEnd, toErModel } from "./adapter";

describe("adapter — toErModel (contracts/api.md /api/data-model)", () => {
  const m = toErModel(fixture);

  it("maps the full payload: lanes in medallion order, every table, declared domains, relationships and architecture", () => {
    expect(m.lanes.map((l) => l.id)).toEqual(["bronze", "silver", "gold", "lakebase"]);
    expect(m.tables).toHaveLength(fixture.tables.length);
    expect(m.domains.map((d) => d.id)).toEqual(fixture.domains.map((d) => d.id));
    expect(m.domains.find((d) => d.id === "snapshot")!.name).toBe("Inventory snapshot");
    expect(m.relationships).toHaveLength(fixture.relationships.length);
    expect(m.architecture.nodes.filter((n) => n.zone === "outside").map((n) => n.id)).toEqual(["jde_e1", "oracle_ebs", "sap_s4"]);
    expect(m.derived).toEqual({ domains: false, relationships: false, architecture: false, primaryKeys: false });
    expect(m.footnote).toContain("Orthova Medical (synthetic)");
  });

  it("keeps the contract's keys, descriptions and stores", () => {
    const fact = m.tables.find((t) => t.name === "fact_inventory_snapshot_daily")!;
    expect(fact.id).toBe("erp_inv_gold.fact_inventory_snapshot_daily");
    expect(fact.primaryKey).toEqual(["snapshot_date", "source_system", "customer_key", "item_key", "inventory_category"]);
    expect(fact.label).toBe("Inventory snapshot fact (daily)");
    expect(fact.comment).toContain("Semi-additive");
    expect(fact.comment).toContain("Served to Lakebase");
    expect(m.tables.find((t) => t.name === "nettable_rule")).toMatchObject({ store: "lakebase", lane: "lakebase", schema: "erpinv_app" });
    const f41021 = m.tables.find((t) => t.name === "jde_f41021")!;
    expect(f41021.label).toBe("JDE F41021 · Item Location");
    expect(f41021.primaryKey).toEqual([]); // declared empty → never guessed
    expect(f41021.columns.find((c) => c.name === "LIMCU")!.comment).toContain("right-justified");
    // every table in exactly one domain
    const placed = m.domains.flatMap((d) => d.tables);
    expect(new Set(placed).size).toBe(placed.length);
    expect(placed.length).toBe(m.tables.length);
  });

  it("derives what a minimal payload lacks and never throws", () => {
    const min = toErModel({ tables: [
      { name: "dim_item", layer: "gold", schema: "erp_inv_gold", columns: [{ name: "item_key", type: "STRING" }, { name: "item_number", type: "STRING" }] },
      { name: "fact_x", layer: "gold", schema: "erp_inv_gold", columns: [{ name: "row_id", type: "STRING" }, { name: "item_key", type: "STRING", fk: "dim_item.item_key" }] },
    ] });
    expect(min.tables.map((t) => t.primaryKey)).toEqual([["item_key"], ["row_id"]]);
    expect(min.relationships).toEqual([expect.objectContaining({ from: { table: "erp_inv_gold.fact_x", columns: ["item_key"] }, to: { table: "erp_inv_gold.dim_item", columns: ["item_key"] } })]);
    expect(min.derived).toEqual({ domains: true, relationships: true, architecture: true, primaryKeys: true });
    expect(min.architecture.nodes.map((n) => n.id)).toEqual(expect.arrayContaining(["jde_e1", "oracle_ebs", "sap_s4", "gold", "app"]));
    expect(() => toErModel(null)).not.toThrow();
    expect(toErModel({}).tables).toEqual([]);
    expect(toErModel({ data: fixture }).tables).toHaveLength(fixture.tables.length);
  });

  it("derived architecture: the ERP families target their bronze tables", () => {
    const noArch = toErModel({ ...fixture, architecture: undefined });
    const jde = noArch.architecture.nodes.find((n) => n.id === "jde_e1")!;
    expect(jde.zone).toBe("outside");
    expect(jde.targets.every((t) => t.startsWith("erp_inv_bronze.jde_"))).toBe(true);
    expect(noArch.architecture.edges.some((e) => e.from === "lakebase" && e.to === "gold" && e.label === "rules_sync")).toBe(true);
  });

  it("helpers", () => {
    expect(laneOf("erp_inv_serving")).toBe("serving");
    expect(laneOf("erpinv_app", "lakebase")).toBe("lakebase");
    expect(familyOf({ name: "sap_mchb" })).toBe("SAP_S4");
    expect(familyOf({ name: "extract_manifest" })).toBe("ALL");
    expect(familyOf({ name: "x", family: "oracle_ebs" })).toBe("ORACLE_EBS");
    expect(ERP_FAMILIES.flatMap((f) => f.instances)).toHaveLength(6);
    expect(inferPrimaryKey([{ name: "customer_key" }])).toEqual(["customer_key"]);
    expect(parseEnd("dim_item.item_key", (r) => (r === "dim_item" ? "erp_inv_gold.dim_item" : null))).toEqual({ table: "erp_inv_gold.dim_item", columns: ["item_key"] });
  });
});

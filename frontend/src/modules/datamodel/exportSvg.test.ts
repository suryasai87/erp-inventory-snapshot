import { describe, expect, it, vi } from "vitest";
import fixture from "../../test/fixtures/dataModel.json";
import { mockRaster } from "./__fixtures__/raster";
import { toErModel } from "./adapter";
import { exportLevel, logosUsed, renderErSvg, svgToPngBlob } from "./exportSvg";
import { layoutEr } from "./layout";
import { LEVELS } from "./types";

const model = toErModel(fixture);
const LOGO = "data:image/png;base64,iVBORw0KGgo=";

describe("SVG export", () => {
  it("every level renders a standalone, well-formed SVG with the logos embedded as data URIs", () => {
    for (const level of LEVELS) {
      const svg = renderErSvg(layoutEr(model, level), model, { logos: { "unity-catalog": LOGO, databricks: LOGO } });
      const doc = new DOMParser().parseFromString(svg, "image/svg+xml");
      expect(doc.getElementsByTagName("parsererror"), level).toHaveLength(0);
      expect(svg.startsWith("<?xml")).toBe(true);
      expect(/viewBox="0 0 [\d.]+ [\d.]+"/.test(svg)).toBe(true);
      expect(doc.getElementsByTagName("image").length).toBeGreaterThan(0);
      expect([...doc.getElementsByTagName("image")].every((i) => i.getAttribute("href") === LOGO)).toBe(true);
    }
  });

  it("names every table at Entities / Columns and the ERP systems at Architecture", () => {
    for (const level of ["entity", "column"] as const) {
      const svg = renderErSvg(layoutEr(model, level), model);
      for (const t of model.tables) expect(svg, `${level} ${t.name}`).toContain(`>${t.name.length > 30 ? t.name.slice(0, 26) : t.name}`);
    }
    const arch = renderErSvg(layoutEr(model, "architecture"), model);
    for (const n of ["JD Edwards E1", "Oracle EBS", "SAP S/4HANA", "Lakebase app"]) expect(arch).toContain(n);
    expect(arch).toContain("Multi-ERP Inventory Snapshot");
    expect(logosUsed(layoutEr(model, "architecture"))).toEqual(expect.arrayContaining(["databricks", "unity-catalog", "lakebase"]));
  });
});

describe("PNG export", () => {
  it("rasterises at 2× the viewBox", async () => {
    const { ctx, sizes } = mockRaster();
    const svg = renderErSvg(layoutEr(model, "domain"), model);
    const [, vw, vh] = /viewBox="0 0 ([\d.]+) ([\d.]+)"/.exec(svg)!.map(Number);
    const blob = await svgToPngBlob(svg, 2);
    expect(blob.type).toBe("image/png");
    expect(sizes[0]).toEqual([Math.round(vw * 2), Math.round(vh * 2)]);
    expect(ctx.drawImage).toHaveBeenCalledTimes(1);
  });

  it("exportLevel names the file <prefix>-<level>", async () => {
    mockRaster();
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    const urls: Blob[] = [];
    Object.assign(URL, { createObjectURL: vi.fn((b: Blob) => { urls.push(b); return "blob:x"; }), revokeObjectURL: vi.fn() });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const svg = await exportLevel("svg", layoutEr(model, "entity"), model, { prefix: "erpinv-data-model" });
    expect(svg.filename).toBe("erpinv-data-model-entities.svg");
    expect(await urls[0].text()).toContain("fact_inventory_snapshot_daily");
    const png = await exportLevel("png", layoutEr(model, "column"), model, { prefix: "erpinv-data-model" });
    expect(png.filename).toBe("erpinv-data-model-columns.png");
    expect(urls[1].type).toBe("image/png");
  });
});

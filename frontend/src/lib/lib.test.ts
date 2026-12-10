import { describe, expect, it } from "vitest";
import { ApiError, apiUrl, sourceOf, toError, withQuery, worstSource, writeErrorText } from "./api";
import { erpName, keyTail, sourcesOf, statusesOf } from "./erp";
import { addDays, compact, daysBetween, pct, qty, qtyDelta, usd, usdDelta } from "./format";
import { META, SRC_LAKEBASE, SRC_SNAPSHOT, SRC_WAREHOUSE } from "../test/fixtures/api";

describe("format", () => {
  it("formats USD compactly (M / K / B) with a real minus sign", () => {
    expect(usd(212_430_000)).toBe("$212.4M");
    expect(usd(85_200)).toBe("$85.2K");
    expect(usd(940)).toBe("$940");
    expect(usd(1_250_000_000)).toBe("$1.25B");
    expect(usd(-1_200_000)).toBe("−$1.2M");
    expect(usd(null)).toBe("—");
    expect(usdDelta(6_400_000)).toBe("+$6.4M");
    expect(usdDelta(0)).toBe("±$0");
  });

  it("formats quantities with the UOM, whole numbers without decimals", () => {
    expect(qty(14, "EA")).toBe("14 EA");
    expect(qty(812.5, "KG")).toBe("812.50 KG");
    expect(qty(1_843_220.5)).toBe("1,843,220.50");
    expect(qtyDelta(-3)).toBe("−3");
    expect(compact(12_345)).toBe("12.3K");
  });

  it("reads nettable_pct as a 0–1 ratio (and tolerates a percent)", () => {
    expect(pct(0.875)).toBe("87.5%");
    expect(pct(87.5)).toBe("87.5%");
    expect(pct(null)).toBe("—");
  });

  it("date arithmetic is UTC", () => {
    expect(addDays("2026-12-09", -89)).toBe("2026-09-11");
    expect(daysBetween("2026-12-09", "2026-11-30")).toBe(-9);
  });
});

describe("api helpers", () => {
  it("builds query strings: comma-separated lists, empty values skipped", () => {
    expect(withQuery("/overview", { date: "2026-12-09", source_system: ["JDE_APAC", "SAP_S4"], category: [], q: "", x: undefined }))
      .toBe("/overview?date=2026-12-09&source_system=JDE_APAC,SAP_S4");
    expect(withQuery("/snapshot", {})).toBe("/snapshot");
    expect(apiUrl("overview")).toBe("/api/overview");
    expect(apiUrl("/api/meta")).toBe("/api/meta");
  });

  it("reads the contract error body {error: {code, message}} and FastAPI's {detail}", () => {
    const e = toError(409, { error: { code: "STALE", message: "rules changed since the request (base 2, current 3)" } });
    expect(e).toBeInstanceOf(ApiError);
    expect([e.status, e.code, e.message]).toEqual([409, "STALE", "rules changed since the request (base 2, current 3)"]);
    expect(writeErrorText(e)).toBe("Conflict (STALE): rules changed since the request (base 2, current 3)");
    expect(toError(422, { detail: [{ msg: "reason too short" }] }).message).toBe("reason too short");
    expect(writeErrorText(toError(503, { error: { code: "store_unavailable", message: "Lakebase is down" } }))).toContain("governed store is unavailable");
  });

  it("picks the source object and the most degraded tier", () => {
    expect(sourceOf({ source: SRC_WAREHOUSE })?.tier).toBe("warehouse");
    expect(sourceOf({ source: { tier: "other" } })).toBeNull();
    expect(sourceOf(null)).toBeNull();
    expect(worstSource(SRC_LAKEBASE, SRC_SNAPSHOT, SRC_WAREHOUSE)?.tier).toBe("snapshot");
    expect(worstSource(null, undefined)).toBeNull();
  });
});

describe("erp vocabulary", () => {
  it("orders sources and statuses from /api/meta with fallbacks", () => {
    expect(sourcesOf(META).map((s) => s.source_system)).toEqual(["JDE_APAC", "JDE_AMER", "JDE_EMEA", "ORA_INTL", "ORA_AMER", "SAP_S4"]);
    expect(sourcesOf(null)).toHaveLength(6);
    expect(statusesOf(null)[0].stock_status).toBe("EXPIRED");
    expect(statusesOf(META).map((s) => s.precedence)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
    expect(erpName("JDE_EMEA", META)).toBe("JD Edwards EMEA 9.1");
    expect(keyTail("ORA_AMER|UNRESOLVED")).toBe("UNRESOLVED");
  });
});

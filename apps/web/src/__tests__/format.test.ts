import { describe, expect, it } from "vitest";
import { int, nf, pct, shortDate, usd } from "@/lib/format";

describe("format helpers", () => {
  it("formats numbers and missing values", () => {
    expect(nf(1234.56)).toBe("1,234.6");
    expect(nf(null)).toBe("n/a");
    expect(nf(Number.NaN)).toBe("n/a");
    expect(int(41.6)).toBe("42");
  });
  it("signs percentages", () => {
    expect(pct(3.21)).toBe("+3.2%");
    expect(pct(-1)).toBe("-1.0%");
    expect(pct(2, 1, false)).toBe("2.0%");
  });
  it("abbreviates large dollar amounts", () => {
    expect(usd(950)).toBe("USD 950");
    expect(usd(125_400)).toBe("USD 125.4k");
  });
  it("formats dates in UTC", () => {
    expect(shortDate("2026-06-01")).toBe("1 Jun");
  });
});

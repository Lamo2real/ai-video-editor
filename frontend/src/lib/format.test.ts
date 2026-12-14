import { describe, expect, it } from "vitest";
import { compactNumber, domainOf, percent, progress } from "./format";

describe("compactNumber", () => {
  it("keeps small numbers whole", () => {
    expect(compactNumber(0)).toBe("0");
    expect(compactNumber(950)).toBe("950");
    expect(compactNumber(999.6)).toBe("1000");
  });
  it("shortens thousands, millions and billions with one decimal", () => {
    expect(compactNumber(12_345)).toBe("12.3K");
    expect(compactNumber(1_000)).toBe("1K");
    expect(compactNumber(2_000_000)).toBe("2M");
    expect(compactNumber(2_450_000)).toBe("2.5M");
    expect(compactNumber(345_600)).toBe("346K");
    expect(compactNumber(3_100_000_000)).toBe("3.1B");
  });
  it("treats missing values as zero", () => {
    expect(compactNumber(null)).toBe("0");
    expect(compactNumber(undefined)).toBe("0");
    expect(compactNumber(Number.NaN)).toBe("0");
  });
});

describe("percent", () => {
  it("shows one decimal under 10% and whole numbers above", () => {
    expect(percent(0.0456)).toBe("4.6%");
    expect(percent(0.123)).toBe("12%");
    expect(percent(0)).toBe("0%");
    expect(percent(null)).toBe("0%");
  });
});

describe("progress", () => {
  it("clamps between 0 and 1", () => {
    expect(progress(500, 1000)).toBe(0.5);
    expect(progress(2000, 1000)).toBe(1);
    expect(progress(null, 1000)).toBe(0);
    expect(progress(5, 0)).toBe(0);
  });
});

describe("domainOf", () => {
  it("returns the bare host", () => {
    expect(domainOf("https://www.tiktok.com/creator-academy")).toBe("tiktok.com");
    expect(domainOf("not a url")).toBe("not a url");
  });
});

import { describe, expect, it } from "vitest";

import {
  formatCurrency,
  formatDateTime,
  formatDuration,
  formatNumber,
  formatPercent,
  UNKNOWN,
} from "./format";

describe("formatters", () => {
  it("render null/undefined as unknown, never as zero", () => {
    expect(formatNumber(null)).toBe(UNKNOWN);
    expect(formatDuration(undefined)).toBe(UNKNOWN);
    expect(formatPercent(null)).toBe(UNKNOWN);
    expect(formatCurrency(null)).toBe("unknown");
    expect(formatDateTime("not a date")).toBe(UNKNOWN);
  });

  it("formats numbers", () => {
    expect(formatNumber(1234)).toBe("1,234");
    expect(formatNumber(1_234_567, { compact: true })).toBe("1.2M");
    expect(formatNumber(0)).toBe("0");
  });

  it("formats decimal-string money with precision for small values", () => {
    expect(formatCurrency("12.5")).toBe("$12.50");
    expect(formatCurrency("0.00123400")).toBe("$0.0012");
    expect(formatCurrency("0.00001234")).toBe("$0.000012");
    expect(formatCurrency(0)).toBe("$0.00");
  });

  it("formats durations in ms", () => {
    expect(formatDuration(0.5)).toBe("0.50 ms");
    expect(formatDuration(250)).toBe("250 ms");
    expect(formatDuration(1500)).toBe("1.50 s");
    expect(formatDuration(125_000)).toBe("2m 5s");
  });

  it("formats ratios as percentages", () => {
    expect(formatPercent(0.975)).toBe("97.5%");
  });
});

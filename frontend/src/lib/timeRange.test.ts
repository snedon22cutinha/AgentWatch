import { describe, expect, it } from "vitest";

import { DEFAULT_TIME_RANGE, parseTimeRange, resolveTimeRange } from "./timeRange";

describe("timeRange", () => {
  it("parses known presets and falls back otherwise", () => {
    expect(parseTimeRange("7d")).toBe("7d");
    expect(parseTimeRange("bogus")).toBe(DEFAULT_TIME_RANGE);
    expect(parseTimeRange(null)).toBe(DEFAULT_TIME_RANGE);
  });

  it("resolves to ISO bounds rounded down to the minute", () => {
    const now = Date.UTC(2026, 11, 7, 12, 30, 45, 123);
    expect(resolveTimeRange("24h", now)).toEqual({
      preset: "24h",
      from: "2026-12-06T12:30:00.000Z",
      to: "2026-12-07T12:30:00.000Z",
    });
    // Same minute → identical bounds (stable query keys).
    expect(resolveTimeRange("1h", now)).toEqual(resolveTimeRange("1h", now + 10_000));
  });
});

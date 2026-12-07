import { describe, expect, it } from "vitest";

import { formatPrice, formatScore } from "./format";
import { bucketStarts, intervalFor, overallQuality, pivotByModel, qualityRows } from "./series";

const iso = (n: number) => new Date(n).toISOString();

describe("buckets", () => {
  it("matches the backend's UTC flooring, with weeks from Monday", () => {
    expect(bucketStarts("2026-03-04T10:30:00Z", "2026-03-04T12:00:00Z", "hour").map(iso)).toEqual([
      "2026-03-04T10:00:00.000Z",
      "2026-03-04T11:00:00.000Z",
    ]);
    expect(bucketStarts("2026-03-08T01:00:00Z", "2026-03-10T00:00:00Z", "week").map(iso)).toEqual([
      "2026-03-02T00:00:00.000Z",
      "2026-03-09T00:00:00.000Z",
    ]);
  });

  it("picks an interval per range", () => {
    expect(["1h", "24h", "7d", "30d", "90d"].map((p) => intervalFor(p as "1h"))).toEqual([
      "hour",
      "hour",
      "day",
      "day",
      "week",
    ]);
  });
});

describe("quality shaping", () => {
  it("leaves unevaluated buckets as gaps, not zeros", () => {
    const rows = qualityRows({
      window: { start: "2026-03-01T00:00:00Z", end: "2026-03-03T00:00:00Z" },
      interval: "day",
      overall: [],
      by_model: [],
      timeseries: [
        { bucket_start: "2026-03-02T00:00:00+00:00", dimension: "clarity", avg_score: 0, count: 1 },
      ],
    });
    expect(rows.map((r) => r.clarity)).toEqual([null, 0]);
    expect(rows.map((r) => r.relevance)).toEqual([null, null]);
  });

  it("pivots per provider and model", () => {
    const row = { provider: "p", model: "m", avg_score: 0.5, count: 2 };
    const pivot = pivotByModel([
      { ...row, dimension: "clarity" },
      { ...row, dimension: "relevance" },
      { ...row, provider: "q", dimension: "clarity" },
    ]);
    expect(pivot).toHaveLength(2);
    expect(Object.keys(pivot[0]!.scores)).toEqual(["clarity", "relevance"]);
  });

  it("weights the overall average by count and stays null with no scores", () => {
    expect(
      overallQuality([
        { avg_score: 1, count: 1 },
        { avg_score: 0.5, count: 3 },
        { avg_score: null, count: 0 },
      ]),
    ).toEqual({ avg: 0.625, count: 4 });
    expect(overallQuality([{ avg_score: null, count: 0 }])).toEqual({ avg: null, count: 0 });
  });
});

describe("score and price formatting", () => {
  it("never turns unknown into zero", () => {
    expect(formatScore(null)).toBe("—");
    expect(formatScore(0)).toBe("0.00");
    expect(formatPrice(null)).toBe("—");
  });

  it("trims padding without rounding", () => {
    expect(formatPrice("3.00000000")).toBe("$3");
    expect(formatPrice("0.07500000")).toBe("$0.075");
    expect(formatPrice("10")).toBe("$10");
    expect(formatPrice("0.00000000")).toBe("$0");
  });
});

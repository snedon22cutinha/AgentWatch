import { describe, expect, it } from "vitest";

import { makeSpan } from "@/test/telemetryFixtures";

import { barGeometry, timelineLength, visibleSpans } from "./spanTree";

const tree = [
  makeSpan({ id: "root", depth: 0 }),
  makeSpan({ id: "a", depth: 1 }),
  makeSpan({ id: "a1", depth: 2 }),
  makeSpan({ id: "b", depth: 1 }),
  makeSpan({ id: "orphan", depth: 0 }),
];
const ids = (collapsed: string[]) => visibleSpans(tree, new Set(collapsed)).map((v) => v.span.id);

describe("visibleSpans", () => {
  it("marks parents", () => {
    expect(visibleSpans(tree, new Set()).map((v) => v.hasChildren)).toEqual([
      true,
      true,
      false,
      false,
      false,
    ]);
  });

  it("hides only the collapsed subtree", () => {
    expect(ids(["a"])).toEqual(["root", "a", "b", "orphan"]);
    expect(ids(["root"])).toEqual(["root", "orphan"]);
    expect(ids(["root", "a"])).toEqual(["root", "orphan"]);
    expect(ids(["b"])).toHaveLength(5); // a leaf has nothing to hide
  });
});

describe("waterfall geometry", () => {
  it("stretches the axis to cover spans ending after the trace", () => {
    expect(timelineLength([makeSpan({ offset_ms: 80, duration_ms: 40 })], 100)).toBe(120);
    expect(timelineLength([], null)).toBe(0);
  });

  it("positions bars in percent and clamps them", () => {
    expect(barGeometry(makeSpan({ offset_ms: 25, duration_ms: 50 }), 100)).toEqual({
      left: 25,
      width: 50,
    });
    expect(barGeometry(makeSpan({ offset_ms: -5, duration_ms: 500 }), 100)).toEqual({
      left: 0,
      width: 100,
    });
  });

  it("gives unfinished spans no width", () => {
    expect(barGeometry(makeSpan({ offset_ms: 10, duration_ms: null }), 100).width).toBeNull();
    expect(barGeometry(makeSpan({ offset_ms: 0, duration_ms: null }), 0).width).toBeNull();
  });
});

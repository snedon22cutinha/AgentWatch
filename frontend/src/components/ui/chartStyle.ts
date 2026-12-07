import { createElement, type ReactElement } from "react";

/** Axis, grid and tooltip styling shared by every chart. */
export const AXIS_PROPS = {
  tick: { fontSize: 11, fill: "#686963" },
  tickLine: false,
  stroke: "#c6c6c1",
} as const;

export const GRID_STROKE = "#ededea";

export const TOOLTIP_PROPS = {
  contentStyle: { border: "1px solid #c6c6c1", borderRadius: 4, fontSize: 12, padding: "6px 10px" },
  labelStyle: { color: "#686963" },
  cursor: { stroke: "#c6c6c1" },
} as const;

/**
 * Lines are drawn without dots, except for a point with a gap on both sides: it has no line
 * segment, so without a dot it would be invisible.
 */
export function isolatedDot(props: {
  key?: string;
  cx?: number;
  cy?: number;
  index: number;
  stroke?: string;
  points?: { value?: unknown }[];
}) {
  const { key, cx, cy, index, stroke, points = [] } = props;
  const has = (i: number) => typeof points[i]?.value === "number";
  const alone = has(index) && !has(index - 1) && !has(index + 1);
  const circle = createElement("circle", {
    key: key ?? index,
    cx,
    cy,
    r: alone ? 2.5 : 0,
    fill: stroke,
  });
  // Recharts types the dot as a generic SVG element.
  return circle as unknown as ReactElement<SVGElement>;
}

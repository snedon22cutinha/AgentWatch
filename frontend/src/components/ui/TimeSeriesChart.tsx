import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { Interval } from "@/types/analytics";

import { AXIS_PROPS, GRID_STROKE, isolatedDot, TOOLTIP_PROPS } from "./chartStyle";
import { formatBucket } from "./chartTime";

export interface TimeSeriesPoint {
  /** ISO bucket start. */
  t: string;
  /** null = no data in this bucket (drawn as a gap, not as 0). */
  value: number | null;
}

/** Thin Recharts wrapper used inside ChartCard. Data must come from an API response. */
export function TimeSeriesChart({
  data,
  height = 240,
  formatValue = (v: number) => String(v),
  color = "#257de0",
  name = "Value",
  interval,
}: {
  data: TimeSeriesPoint[];
  height?: number;
  formatValue?: (value: number) => string;
  color?: string;
  name?: string;
  interval?: Interval;
}) {
  const axisDate = (iso: string) => formatBucket(iso, interval);
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
        <CartesianGrid stroke={GRID_STROKE} vertical={false} />
        <XAxis dataKey="t" tickFormatter={axisDate} {...AXIS_PROPS} minTickGap={24} />
        <YAxis tickFormatter={formatValue} {...AXIS_PROPS} width={56} />
        <Tooltip
          {...TOOLTIP_PROPS}
          labelFormatter={(label) => axisDate(String(label))}
          formatter={(value) => [typeof value === "number" ? formatValue(value) : "—", name]}
        />
        <Line
          type="monotone"
          dataKey="value"
          name={name}
          stroke={color}
          strokeWidth={2}
          dot={isolatedDot}
          connectNulls={false}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}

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
  color = "#4f46e5",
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
        <CartesianGrid stroke="#e2e8f0" strokeDasharray="3 3" vertical={false} />
        <XAxis
          dataKey="t"
          tickFormatter={axisDate}
          tick={{ fontSize: 11 }}
          stroke="#94a3b8"
          minTickGap={24}
        />
        <YAxis tickFormatter={formatValue} tick={{ fontSize: 11 }} stroke="#94a3b8" width={56} />
        <Tooltip
          labelFormatter={(label) => axisDate(String(label))}
          formatter={(value) => [typeof value === "number" ? formatValue(value) : "—", name]}
        />
        <Line
          type="monotone"
          dataKey="value"
          name={name}
          stroke={color}
          strokeWidth={2}
          dot={{ r: 2 }}
          connectNulls={false}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}

import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { UNKNOWN } from "@/lib/format";
import type { ChartRow } from "@/lib/series";
import type { Interval } from "@/types/analytics";

import { formatBucket } from "./chartTime";

/** Categorical colours in fixed order (colour-blind checked). At most four series per chart. */
export const SERIES_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"] as const;

export interface Series {
  key: string;
  label: string;
}

/**
 * Several lines over time, with a legend and a table of the same numbers (two of the colours are
 * light on white, so colour is never the only way to read a value).
 */
export function MultiSeriesChart({
  rows,
  series,
  interval,
  formatValue,
  height = 240,
  yDomain,
}: {
  rows: ChartRow[];
  series: Series[];
  interval: Interval;
  formatValue: (value: number) => string;
  height?: number;
  /** Fixed axis bounds, for metrics with a natural scale. */
  yDomain?: [number, number];
}) {
  return (
    <div>
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="#e2e8f0" vertical={false} />
          <XAxis
            dataKey="t"
            tickFormatter={(t: string) => formatBucket(t, interval)}
            tick={{ fontSize: 11 }}
            stroke="#94a3b8"
            minTickGap={24}
          />
          <YAxis
            domain={yDomain}
            tickFormatter={formatValue}
            tick={{ fontSize: 11 }}
            stroke="#94a3b8"
            width={56}
          />
          <Tooltip
            labelFormatter={(t) => formatBucket(String(t), interval)}
            formatter={(value) => (typeof value === "number" ? formatValue(value) : UNKNOWN)}
          />
          <Legend
            formatter={(value: string) => <span className="text-xs text-slate-600">{value}</span>}
          />
          {series.map((s, i) => (
            <Line
              key={s.key}
              // A function accessor: model names contain dots, which a string key would split.
              dataKey={(row: ChartRow) => row[s.key]}
              name={s.label}
              stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
              strokeWidth={2}
              dot={{ r: 2 }}
              connectNulls={false}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
      <details className="mt-2 text-xs text-slate-600">
        <summary className="cursor-pointer">View as table</summary>
        <div className="mt-2 max-h-48 overflow-auto">
          <table className="min-w-full tabular-nums">
            <thead>
              <tr>
                <th className="pr-3 text-left font-medium">Time</th>
                {series.map((s) => (
                  <th key={s.key} className="px-2 text-right font-medium">
                    {s.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows
                .filter((row) => series.some((s) => typeof row[s.key] === "number"))
                .map((row) => (
                  <tr key={row.t}>
                    <td className="pr-3">{formatBucket(row.t, interval)}</td>
                    {series.map((s) => {
                      const v = row[s.key];
                      return (
                        <td key={s.key} className="px-2 text-right">
                          {typeof v === "number" ? formatValue(v) : UNKNOWN}
                        </td>
                      );
                    })}
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

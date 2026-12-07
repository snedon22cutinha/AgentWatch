import { useQuery } from "@tanstack/react-query";

import { analyticsApi, type TimeWindow } from "@/api/analytics";
import { queryKeys } from "@/api/queryKeys";
import type { Interval, Metric } from "@/types/analytics";

import { ChartCard } from "./ChartCard";
import { TimeSeriesChart } from "./TimeSeriesChart";

/** One metric from `/analytics/timeseries`, with its own loading / error / empty states. */
export function MetricChart({
  title,
  projectId,
  window,
  metric,
  interval,
  formatValue,
  height = 200,
  className,
}: {
  title: string;
  projectId: string;
  window: TimeWindow;
  metric: Metric;
  interval: Interval;
  formatValue: (value: number) => string;
  height?: number;
  className?: string;
}) {
  const query = useQuery({
    queryKey: queryKeys.analytics(projectId, "series", metric, interval, window.from, window.to),
    queryFn: ({ signal }) =>
      analyticsApi.timeseries(projectId, window, { metric, interval }, signal),
  });
  const points = query.data?.points ?? [];
  return (
    <ChartCard
      title={title}
      height={height}
      className={className}
      isLoading={query.isPending}
      error={query.error}
      onRetry={() => void query.refetch()}
      // Counts come back as real zeros; an all-zero or all-null series has nothing to show.
      isEmpty={points.every((p) => p.value === null || (p.value === 0 && isCount(metric)))}
    >
      <TimeSeriesChart
        name={title}
        height={height}
        interval={interval}
        formatValue={formatValue}
        data={points.map((p) => ({ t: p.bucket_start, value: p.value }))}
      />
    </ChartCard>
  );
}

const isCount = (metric: Metric) => metric === "traces" || metric === "errors";

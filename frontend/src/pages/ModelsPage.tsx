import { useQueries, useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { analyticsApi, type TimeWindow } from "@/api/analytics";
import { queryKeys } from "@/api/queryKeys";
import { ProjectGate } from "@/components/layout/ProjectGate";
import { Card } from "@/components/ui/Card";
import { ChartCard } from "@/components/ui/ChartCard";
import { DataTable, type Column } from "@/components/ui/DataTable";
import { EmptyState } from "@/components/ui/EmptyState";
import { MultiSeriesChart, SERIES_COLORS } from "@/components/ui/MultiSeriesChart";
import { PageHeader } from "@/components/ui/PageHeader";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useGlobalSearch } from "@/hooks/useGlobalSearch";
import { useTimeRange } from "@/hooks/useTimeRange";
import { formatCurrency, formatDuration, formatNumber, UNKNOWN } from "@/lib/format";
import { intervalFor, type ChartRow } from "@/lib/series";
import type { BreakdownRow, Interval } from "@/types/analytics";
import type { Project } from "@/types/project";

export function ModelsPage() {
  return (
    <div className="space-y-4">
      <PageHeader
        title="Models & Cost"
        description="Estimated costs come from your price table; reported costs come from the provider."
      />
      <ProjectGate>{(project) => <Models project={project} />}</ProjectGate>
    </div>
  );
}

const modelLabel = (r: BreakdownRow) =>
  [r.provider, r.key ?? "unknown model"].filter(Boolean).join(" / ");

function Models({ project }: { project: Project }) {
  const { from, to, preset } = useTimeRange();
  const window = { from, to };
  const search = useGlobalSearch();
  const query = useQuery({
    queryKey: queryKeys.analytics(project.id, "breakdown", "model", from, to),
    queryFn: ({ signal }) => analyticsApi.breakdown(project.id, window, "model", signal),
  });

  const columns: Column<BreakdownRow>[] = [
    { key: "model", header: "Model", cell: modelLabel },
    { key: "count", header: "Calls", align: "right", cell: (r) => formatNumber(r.count) },
    {
      key: "in",
      header: "Input tokens",
      align: "right",
      cell: (r) => formatNumber(r.input_tokens),
    },
    {
      key: "out",
      header: "Output tokens",
      align: "right",
      cell: (r) => formatNumber(r.output_tokens),
    },
    {
      key: "est",
      header: "Est. cost",
      align: "right",
      cell: (r) => (
        <>
          {formatCurrency(r.estimated_cost_usd)}
          {r.estimated_cost_usd !== null && r.no_pricing_spans + r.no_usage_spans > 0 ? (
            <span className="ml-1 text-xs text-amber-700">partial</span>
          ) : null}
        </>
      ),
    },
    {
      key: "rep",
      header: "Reported cost",
      align: "right",
      cell: (r) => formatCurrency(r.reported_cost_usd, "not reported"),
    },
    { key: "p95", header: "p95", align: "right", cell: (r) => formatDuration(r.p95_ms) },
    {
      key: "flags",
      header: "Cost coverage",
      cell: (r) =>
        r.no_pricing_spans + r.no_usage_spans === 0 ? (
          UNKNOWN
        ) : (
          <span className="flex gap-2">
            {r.no_pricing_spans > 0 ? (
              <span className="flex items-center gap-1">
                <StatusBadge status="no_pricing" />
                {formatNumber(r.no_pricing_spans)}
              </span>
            ) : null}
            {r.no_usage_spans > 0 ? (
              <span className="flex items-center gap-1">
                <StatusBadge status="no_usage" />
                {formatNumber(r.no_usage_spans)}
              </span>
            ) : null}
          </span>
        ),
    },
  ];

  return (
    <QueryBoundary query={query}>
      {(data) => {
        // Only named models can be charted. Skip a provider-less row whose name is shared:
        // filtering by name alone would mix in the other providers.
        const charted = data.items
          .filter(
            (r) =>
              r.key !== null &&
              (r.provider !== null || data.items.filter((o) => o.key === r.key).length === 1),
          )
          .slice(0, SERIES_COLORS.length);
        const unpriced = data.items.some((r) => r.no_pricing_spans > 0);
        return (
          <div className="space-y-4">
            {unpriced ? (
              <p role="note" className="rounded-md bg-amber-50 p-3 text-sm text-amber-800">
                Some calls have no configured price, so their cost is unknown and left out of the
                totals.{" "}
                <Link to={`/settings${search}`} className="underline">
                  Add model prices
                </Link>
              </p>
            ) : null}
            <Card>
              <DataTable
                caption="Usage and cost by model"
                columns={columns}
                rows={data.items}
                rowKey={(r) => JSON.stringify([r.provider, r.key])}
                empty={<EmptyState description="No LLM calls in this time range." />}
              />
            </Card>
            {charted.length > 0 ? (
              <>
                {data.items.length > charted.length ? (
                  <p className="text-xs text-slate-500">
                    Charts show the {charted.length} most-called models; the table lists all.
                  </p>
                ) : null}
                <div className="grid gap-4 xl:grid-cols-2">
                  {(["tokens", "cost"] as const).map((metric) => (
                    <ModelChart
                      key={metric}
                      metric={metric}
                      projectId={project.id}
                      window={window}
                      interval={intervalFor(preset)}
                      models={charted}
                    />
                  ))}
                </div>
              </>
            ) : null}
          </div>
        );
      }}
    </QueryBoundary>
  );
}

function ModelChart({
  metric,
  projectId,
  window,
  interval,
  models,
}: {
  metric: "tokens" | "cost";
  projectId: string;
  window: TimeWindow;
  interval: Interval;
  models: BreakdownRow[];
}) {
  const queries = useQueries({
    queries: models.map((m) => ({
      queryKey: queryKeys.analytics(
        projectId,
        "series",
        metric,
        interval,
        window.from,
        window.to,
        m.provider,
        m.key,
      ),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        analyticsApi.timeseries(
          projectId,
          window,
          { metric, interval, model: m.key ?? undefined, provider: m.provider ?? undefined },
          signal,
        ),
    })),
  });
  const series = models.map((m, i) => ({ key: `s${i}`, label: modelLabel(m) }));
  const rows: ChartRow[] = (queries[0]?.data?.points ?? []).map((p, index) => {
    const row: ChartRow = { t: p.bucket_start };
    queries.forEach((q, i) => {
      row[`s${i}`] = q.data?.points[index]?.value ?? null;
    });
    return row;
  });
  return (
    <ChartCard
      title={metric === "tokens" ? "Tokens by model" : "Estimated cost by model"}
      isLoading={queries.some((q) => q.isPending)}
      error={queries.find((q) => q.error)?.error}
      onRetry={() => queries.forEach((q) => void q.refetch())}
      isEmpty={rows.every((r) => series.every((s) => r[s.key] === null))}
    >
      <MultiSeriesChart
        rows={rows}
        series={series}
        interval={interval}
        formatValue={(v) =>
          metric === "cost" ? formatCurrency(v) : formatNumber(v, { compact: true })
        }
      />
    </ChartCard>
  );
}

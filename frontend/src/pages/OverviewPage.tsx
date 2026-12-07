import { useQuery } from "@tanstack/react-query";

import { analyticsApi } from "@/api/analytics";
import { queryKeys } from "@/api/queryKeys";
import { ProjectGate } from "@/components/layout/ProjectGate";
import { Card } from "@/components/ui/Card";
import { ErrorState } from "@/components/ui/ErrorState";
import { KpiCard } from "@/components/ui/KpiCard";
import { MetricChart } from "@/components/ui/MetricChart";
import { PageHeader } from "@/components/ui/PageHeader";
import { useTimeRange } from "@/hooks/useTimeRange";
import {
  formatCurrency,
  formatDuration,
  formatNumber,
  formatPercent,
  formatScore,
} from "@/lib/format";
import { intervalFor, overallQuality } from "@/lib/series";
import type { Project } from "@/types/project";

export function OverviewPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Overview" />
      <ProjectGate>{(project) => <Overview project={project} />}</ProjectGate>
    </div>
  );
}

function Overview({ project }: { project: Project }) {
  const { from, to, preset } = useTimeRange();
  const window = { from, to };
  const interval = intervalFor(preset);
  const summary = useQuery({
    queryKey: queryKeys.analytics(project.id, "summary", from, to),
    queryFn: ({ signal }) => analyticsApi.summary(project.id, window, signal),
  });
  const s = summary.data;
  const loading = summary.isPending;
  const quality = s ? overallQuality(s.quality) : null;
  const chart = { projectId: project.id, window, interval };

  return (
    <div className="space-y-4">
      {summary.isError ? (
        <Card>
          <ErrorState error={summary.error} onRetry={() => void summary.refetch()} />
        </Card>
      ) : (
        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <KpiCard
            label="Traces"
            loading={loading}
            value={formatNumber(s?.traces.total)}
            hint={s ? `${formatNumber(s.traces.running)} still running` : null}
          />
          <KpiCard
            label="Success rate"
            loading={loading}
            value={formatPercent(s?.traces.success_rate)}
            hint={s ? `${formatNumber(s.traces.error)} failed` : null}
          />
          <KpiCard
            label="p95 latency"
            loading={loading}
            value={formatDuration(s?.latency.p95_ms)}
            hint={s ? `p50 ${formatDuration(s.latency.p50_ms)}` : null}
          />
          <KpiCard
            label="Tokens"
            loading={loading}
            value={formatNumber(s?.tokens.total_tokens, { compact: true })}
          />
          <KpiCard
            label="Estimated cost"
            loading={loading}
            value={formatCurrency(s?.cost.estimated_cost_usd)}
            hint={
              s && s.unknown_cost_spans > 0
                ? `Excludes ${formatNumber(s.unknown_cost_spans)} LLM spans with unknown cost`
                : null
            }
          />
          <KpiCard
            label="Average quality"
            loading={loading}
            value={formatScore(quality?.avg)}
            hint={quality ? `${formatNumber(quality.count)} scores (0–1)` : null}
          />
        </dl>
      )}
      <div className="grid gap-4 xl:grid-cols-2">
        <MetricChart
          title="Traces over time"
          metric="traces"
          formatValue={formatNumber}
          {...chart}
        />
        <MetricChart title="Failed traces" metric="errors" formatValue={formatNumber} {...chart} />
        <MetricChart
          title="Success rate over time"
          metric="success_rate"
          formatValue={(v) => formatPercent(v, 0)}
          {...chart}
        />
        <MetricChart
          title="p95 latency over time"
          metric="latency_p95"
          formatValue={formatDuration}
          {...chart}
        />
        <MetricChart
          title="Tokens over time"
          metric="tokens"
          formatValue={(v) => formatNumber(v, { compact: true })}
          {...chart}
        />
        <MetricChart
          title="Estimated cost over time"
          metric="cost"
          formatValue={formatCurrency}
          {...chart}
        />
      </div>
    </div>
  );
}

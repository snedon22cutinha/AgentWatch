import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, Navigate, useParams, useSearchParams } from "react-router";

import { queryKeys } from "@/api/queryKeys";
import { telemetryApi } from "@/api/telemetry";
import {
  ErrorBlock,
  EvaluationList,
  SpanDetailPanel,
  TextBlock,
} from "@/components/traces/Details";
import { SpanWaterfall } from "@/components/traces/SpanWaterfall";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { KpiCard } from "@/components/ui/KpiCard";
import { KpiStrip } from "@/components/ui/KpiStrip";
import { PageHeader } from "@/components/ui/PageHeader";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { PROJECT_PARAM } from "@/hooks/useCurrentProject";
import { useGlobalSearch } from "@/hooks/useGlobalSearch";
import { formatCurrency, formatDateTime, formatDuration, formatNumber } from "@/lib/format";
import type { TraceDetail } from "@/types/telemetry";

const SPAN_PARAM = "span";

export function TraceDetailPage() {
  const { traceId = "" } = useParams();
  const search = useGlobalSearch();
  const [params] = useSearchParams();
  const projectId = params.get(PROJECT_PARAM);
  const [openedIn, setOpenedIn] = useState(projectId);
  if (openedIn === null && projectId !== null) setOpenedIn(projectId);

  const query = useQuery({
    queryKey: queryKeys.trace(traceId),
    queryFn: ({ signal }) => telemetryApi.trace(traceId, signal),
  });

  // Switching project must not leave another project's trace on screen.
  if (openedIn !== null && projectId !== openedIn) return <Navigate to={`/traces${search}`} />;

  return (
    <div className="space-y-4">
      <Link to={`/traces${search}`} className="text-sm text-accent-600 underline">
        ← All traces
      </Link>
      <QueryBoundary query={query} errorTitle="Couldn't load this trace">
        {(trace) => <Trace trace={trace} />}
      </QueryBoundary>
    </div>
  );
}

function Trace({ trace }: { trace: TraceDetail }) {
  const [params, setParams] = useSearchParams();
  const selected =
    trace.spans.find((s) => s.id === params.get(SPAN_PARAM)) ?? trace.spans[0] ?? null;
  const select = (id: string) => {
    const next = new URLSearchParams(params);
    next.set(SPAN_PARAM, id);
    setParams(next, { replace: true });
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <PageHeader title={trace.name} description={formatDateTime(trace.started_at)} />
        <StatusBadge status={trace.status} />
      </div>
      <KpiStrip className="grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Duration" value={formatDuration(trace.duration_ms)} />
        <KpiCard
          label="Tokens in / out"
          value={`${formatNumber(trace.total_input_tokens)} / ${formatNumber(trace.total_output_tokens)}`}
        />
        <KpiCard
          label="Estimated cost"
          value={formatCurrency(trace.total_estimated_cost_usd)}
          hint={
            trace.cost_complete || trace.llm_spans === 0
              ? null
              : `Partial: ${trace.llm_spans_without_price} spans without a price, ${trace.llm_spans_without_usage} without usage`
          }
        />
        <KpiCard label="Errors" value={formatNumber(trace.error_count)} />
      </KpiStrip>
      {trace.error ? <ErrorBlock error={trace.error} /> : null}
      <Card title="Timeline">
        {trace.spans_truncated ? (
          <p className="mb-2 text-sm text-amber-700">
            This trace is very large; only the first {formatNumber(trace.spans.length)} spans are
            shown.
          </p>
        ) : null}
        {trace.spans.length === 0 ? (
          <EmptyState description="No spans have arrived for this trace." />
        ) : (
          <SpanWaterfall
            spans={trace.spans}
            durationMs={trace.duration_ms}
            selectedId={selected?.id ?? null}
            onSelect={select}
          />
        )}
      </Card>
      {selected ? <SpanDetailPanel span={selected} /> : null}
      <Card title="Trace input and output">
        <div className="space-y-4">
          <TextBlock label="Input" text={trace.input} />
          <TextBlock label="Output" text={trace.output} />
          {trace.evaluations.length > 0 ? <EvaluationList evaluations={trace.evaluations} /> : null}
        </div>
      </Card>
    </div>
  );
}

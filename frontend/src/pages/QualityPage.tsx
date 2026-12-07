import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { analyticsApi } from "@/api/analytics";
import { queryKeys } from "@/api/queryKeys";
import { ProjectGate } from "@/components/layout/ProjectGate";
import { Card } from "@/components/ui/Card";
import { DataTable, type Column } from "@/components/ui/DataTable";
import { EmptyState } from "@/components/ui/EmptyState";
import { KpiCard } from "@/components/ui/KpiCard";
import { KpiStrip } from "@/components/ui/KpiStrip";
import { MultiSeriesChart } from "@/components/ui/MultiSeriesChart";
import { PageHeader } from "@/components/ui/PageHeader";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { SelectField } from "@/components/ui/SelectField";
import { useGlobalSearch } from "@/hooks/useGlobalSearch";
import { useTimeRange } from "@/hooks/useTimeRange";
import { formatDateTime, formatNumber, formatScore, UNKNOWN } from "@/lib/format";
import { intervalFor, pivotByModel, qualityRows, type ModelQualityRow } from "@/lib/series";
import { DIMENSION_LABELS, DIMENSIONS, type Dimension, type LowScore } from "@/types/analytics";
import type { Project } from "@/types/project";

const PAGE_SIZE = 20;

export function QualityPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Quality" description="Evaluation scores from 0 to 1." />
      <ProjectGate>{(project) => <Quality project={project} />}</ProjectGate>
    </div>
  );
}

const modelColumns: Column<ModelQualityRow>[] = [
  {
    key: "model",
    header: "Model",
    cell: (r) =>
      r.model ? [r.provider, r.model].filter(Boolean).join(" / ") : "No model recorded",
  },
  ...DIMENSIONS.map((d): Column<ModelQualityRow> => ({
    key: d,
    header: DIMENSION_LABELS[d],
    align: "right",
    cell: (r) => {
      const s = r.scores[d];
      return s ? `${formatScore(s.avg)} (${formatNumber(s.count)})` : UNKNOWN;
    },
  })),
];

function Quality({ project }: { project: Project }) {
  const { from, to, preset } = useTimeRange();
  const interval = intervalFor(preset);
  const query = useQuery({
    queryKey: queryKeys.analytics(project.id, "quality", interval, from, to),
    queryFn: ({ signal }) => analyticsApi.quality(project.id, { from, to }, interval, signal),
  });

  return (
    <QueryBoundary
      query={query}
      isEmpty={(d) => d.overall.every((o) => o.count === 0)}
      empty={
        <Card>
          <EmptyState description="Nothing has been evaluated in this time range. Quality evaluation is off unless the server sets EVALUATION_ENABLED=true." />
        </Card>
      }
    >
      {(data) => (
        <div className="space-y-4">
          <KpiStrip className="grid-cols-2 xl:grid-cols-4">
            {data.overall.map((o) => (
              <KpiCard
                key={o.dimension}
                label={DIMENSION_LABELS[o.dimension]}
                value={formatScore(o.avg_score)}
                hint={`${formatNumber(o.count)} scores`}
              />
            ))}
          </KpiStrip>
          <Card title="Scores over time">
            <MultiSeriesChart
              rows={qualityRows(data)}
              series={DIMENSIONS.map((d) => ({ key: d, label: DIMENSION_LABELS[d] }))}
              interval={data.interval}
              formatValue={formatScore}
              yDomain={[0, 1]}
            />
          </Card>
          <Card title="By model (score and number of scores)">
            <DataTable
              caption="Quality by model"
              columns={modelColumns}
              rows={pivotByModel(data.by_model)}
              rowKey={(r) => JSON.stringify([r.provider, r.model])}
            />
          </Card>
          <LowScores project={project} from={from} to={to} />
        </div>
      )}
    </QueryBoundary>
  );
}

function LowScores({ project, from, to }: { project: Project; from: string; to: string }) {
  const search = useGlobalSearch();
  const [maxScore, setMaxScore] = useState("0.5");
  const [dimension, setDimension] = useState<Dimension | "">("");
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: queryKeys.analytics(project.id, "low", maxScore, dimension, from, to, offset),
    queryFn: ({ signal }) =>
      analyticsApi.lowScores(
        project.id,
        { from, to },
        {
          max_score: Number(maxScore),
          dimension: dimension || undefined,
          limit: PAGE_SIZE,
          offset,
        },
        signal,
      ),
  });

  const columns: Column<LowScore>[] = [
    { key: "score", header: "Score", align: "right", cell: (r) => formatScore(r.score) },
    { key: "dimension", header: "Dimension", cell: (r) => DIMENSION_LABELS[r.dimension] },
    {
      key: "where",
      header: "Trace",
      cell: (r) => {
        if (!r.trace_id) return UNKNOWN;
        const params = new URLSearchParams(search);
        if (r.span_id) params.set("span", r.span_id);
        return (
          <Link
            to={`/traces/${r.trace_id}?${params.toString()}`}
            className="text-accent-600 underline"
          >
            {r.trace_name ?? "Open trace"}
          </Link>
        );
      },
    },
    { key: "model", header: "Model", cell: (r) => r.model ?? UNKNOWN },
    {
      key: "why",
      header: "Rationale",
      className: "whitespace-normal max-w-md",
      cell: (r) => r.rationale ?? UNKNOWN,
    },
    { key: "when", header: "When", cell: (r) => formatDateTime(r.occurred_at) },
  ];

  return (
    <Card title="Low scores">
      <div className="mb-3 flex flex-wrap gap-3">
        <SelectField
          label="Score at or below"
          value={maxScore}
          onChange={(e) => {
            setMaxScore(e.target.value);
            setOffset(0);
          }}
          options={["0.25", "0.5", "0.75"].map((v) => ({ value: v, label: v }))}
        />
        <SelectField
          label="Dimension"
          value={dimension}
          onChange={(e) => {
            setDimension(e.target.value as Dimension | "");
            setOffset(0);
          }}
          options={[
            { value: "", label: "All dimensions" },
            ...DIMENSIONS.map((d) => ({ value: d, label: DIMENSION_LABELS[d] })),
          ]}
        />
      </div>
      <QueryBoundary query={query}>
        {(data) => (
          <DataTable
            caption="Low scores"
            columns={columns}
            rows={data.items}
            rowKey={(r) => r.evaluation_id}
            empty={<EmptyState title="No scores at or below this value" />}
            pagination={{ total: data.total, limit: PAGE_SIZE, offset, onOffsetChange: setOffset }}
          />
        )}
      </QueryBoundary>
    </Card>
  );
}

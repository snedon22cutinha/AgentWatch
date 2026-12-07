import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";

import { queryKeys } from "@/api/queryKeys";
import { telemetryApi } from "@/api/telemetry";
import { ProjectGate } from "@/components/layout/ProjectGate";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { DataTable, type Column } from "@/components/ui/DataTable";
import { EmptyState } from "@/components/ui/EmptyState";
import { FormField } from "@/components/ui/FormField";
import { PageHeader } from "@/components/ui/PageHeader";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { SelectField } from "@/components/ui/SelectField";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useGlobalSearch } from "@/hooks/useGlobalSearch";
import { useTimeRange } from "@/hooks/useTimeRange";
import {
  formatCurrency,
  formatDateTime,
  formatDuration,
  formatNumber,
  UNKNOWN,
} from "@/lib/format";
import {
  parseTraceFilters,
  TRACE_SORTS,
  traceQuery,
  writeTraceFilters,
  type TraceFilters,
} from "@/lib/traceFilters";
import type { Project } from "@/types/project";
import type { TraceListItem } from "@/types/telemetry";

const PAGE_SIZE = 50;

export function TracesPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Traces" />
      <ProjectGate>{(project) => <Traces project={project} />}</ProjectGate>
    </div>
  );
}

function Traces({ project }: { project: Project }) {
  const [params, setParams] = useSearchParams();
  const filters = parseTraceFilters(params);
  const apply = (next: TraceFilters) => setParams(writeTraceFilters(params, next));
  const { from, to } = useTimeRange();
  const key = JSON.stringify([filters, from, to]);
  return (
    <div className="space-y-4">
      {/* Remount when the URL changes (e.g. back button) so the inputs follow it. */}
      <Filters key={JSON.stringify(filters)} filters={filters} onApply={apply} />
      {/* New filters or time range start again from the first page. */}
      <Results key={key} project={project} filters={filters} from={from} to={to} />
    </div>
  );
}

function Filters({
  filters,
  onApply,
}: {
  filters: TraceFilters;
  onApply: (f: TraceFilters) => void;
}) {
  const [draft, setDraft] = useState(filters);
  const set = <K extends keyof TraceFilters>(k: K, v: TraceFilters[K]) =>
    setDraft((d) => ({ ...d, [k]: v }));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onApply(draft);
  };
  return (
    <Card>
      <form
        onSubmit={submit}
        aria-label="Trace filters"
        className="grid items-end gap-3 sm:grid-cols-2 xl:grid-cols-4"
      >
        <FormField
          label="Name contains"
          value={draft.name}
          maxLength={200}
          onChange={(e) => set("name", e.target.value)}
        />
        <FormField
          label="Model"
          value={draft.model}
          maxLength={160}
          onChange={(e) => set("model", e.target.value)}
        />
        <FormField
          label="Min duration (ms)"
          type="number"
          min={0}
          value={draft.minDurationMs}
          onChange={(e) => set("minDurationMs", e.target.value)}
        />
        <SelectField
          label="Status"
          value={draft.status}
          onChange={(e) => set("status", e.target.value as TraceFilters["status"])}
          options={[
            { value: "", label: "Any" },
            { value: "success", label: "Success" },
            { value: "error", label: "Error" },
            { value: "running", label: "Running" },
          ]}
        />
        <SelectField
          label="Sort by"
          value={draft.sort}
          onChange={(e) => set("sort", e.target.value as TraceFilters["sort"])}
          options={TRACE_SORTS}
        />
        <SelectField
          label="Order"
          value={draft.order}
          onChange={(e) => set("order", e.target.value as TraceFilters["order"])}
          options={[
            { value: "desc", label: "Descending" },
            { value: "asc", label: "Ascending" },
          ]}
        />
        <label className="flex items-center gap-2 pb-2 text-sm text-ink-700">
          <input
            type="checkbox"
            checked={draft.hasError}
            onChange={(e) => set("hasError", e.target.checked)}
          />
          Has errors
        </label>
        <div className="flex gap-2">
          <Button type="submit">Apply</Button>
          <Button
            variant="secondary"
            onClick={() => onApply(parseTraceFilters(new URLSearchParams()))}
          >
            Reset
          </Button>
        </div>
      </form>
    </Card>
  );
}

function Results({
  project,
  filters,
  from,
  to,
}: {
  project: Project;
  filters: TraceFilters;
  from: string;
  to: string;
}) {
  const search = useGlobalSearch();
  // Keyset pagination: remember the cursor of every page visited, to go back.
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1] ?? null;
  const query = useQuery({
    queryKey: queryKeys.traces(project.id, filters, from, to, cursor),
    queryFn: ({ signal }) =>
      telemetryApi.traces(
        project.id,
        {
          ...traceQuery(filters),
          from,
          to,
          limit: PAGE_SIZE,
          cursor,
          include_total: true,
        },
        signal,
      ),
  });

  const columns: Column<TraceListItem>[] = [
    {
      key: "name",
      header: "Trace",
      cell: (t) => (
        <Link to={`/traces/${t.id}${search}`} className="font-medium text-accent-600 underline">
          {t.name}
        </Link>
      ),
    },
    { key: "status", header: "Status", cell: (t) => <StatusBadge status={t.status} /> },
    { key: "started", header: "Started", cell: (t) => formatDateTime(t.started_at) },
    {
      key: "duration",
      header: "Duration",
      align: "right",
      cell: (t) => formatDuration(t.duration_ms),
    },
    { key: "spans", header: "Spans", align: "right", cell: (t) => formatNumber(t.span_count) },
    { key: "errors", header: "Errors", align: "right", cell: (t) => formatNumber(t.error_count) },
    {
      key: "tokens",
      header: "Tokens in / out",
      align: "right",
      cell: (t) => `${formatNumber(t.total_input_tokens)} / ${formatNumber(t.total_output_tokens)}`,
    },
    {
      key: "cost",
      header: "Est. cost",
      align: "right",
      cell: (t) => (
        <>
          {formatCurrency(t.total_estimated_cost_usd)}
          {t.total_estimated_cost_usd !== null && !t.cost_complete ? (
            <span className="ml-1 text-xs text-amber-700">partial</span>
          ) : null}
        </>
      ),
    },
    {
      key: "models",
      className: "font-mono text-[13px]",
      header: "Models",
      cell: (t) => t.models.join(", ") || UNKNOWN,
    },
  ];

  return (
    <Card>
      <QueryBoundary query={query} errorTitle="Couldn't load traces">
        {(data) => (
          <>
            <DataTable
              caption="Traces"
              columns={columns}
              rows={data.items}
              rowKey={(t) => t.id}
              empty={<EmptyState description="No traces match this time range and filters." />}
            />
            {data.items.length > 0 || cursors.length > 1 ? (
              <nav
                aria-label="Pagination"
                className="flex items-center justify-between border-t border-ink-100 px-3 py-2 text-sm text-ink-600"
              >
                <p>
                  Page {cursors.length}
                  {data.total === null ? "" : ` · ${formatNumber(data.total)} traces`}
                </p>
                <div className="flex gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={cursors.length === 1}
                    onClick={() => setCursors((c) => c.slice(0, -1))}
                  >
                    Previous
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={data.next_cursor === null}
                    onClick={() => setCursors((c) => [...c, data.next_cursor])}
                  >
                    Next
                  </Button>
                </div>
              </nav>
            ) : null}
          </>
        )}
      </QueryBoundary>
    </Card>
  );
}

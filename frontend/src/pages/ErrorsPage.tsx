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
import { useGlobalSearch } from "@/hooks/useGlobalSearch";
import { useTimeRange } from "@/hooks/useTimeRange";
import { formatDateTime, formatNumber, UNKNOWN } from "@/lib/format";
import type { Project } from "@/types/project";
import type { ErrorGroup } from "@/types/telemetry";

const PAGE_SIZE = 25;

export function ErrorsPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Errors" description="Errors grouped by type and message." />
      <ProjectGate>{(project) => <Errors project={project} />}</ProjectGate>
    </div>
  );
}

function Errors({ project }: { project: Project }) {
  const [params, setParams] = useSearchParams();
  const { from, to } = useTimeRange();
  const q = params.get("q") ?? "";
  const errorType = params.get("error_type") ?? "";
  const rawSort = params.get("sort");
  const sort = rawSort === "count" || rawSort === "first_seen" ? rawSort : "last_seen";

  const apply = (next: { q: string; error_type: string; sort: string }) => {
    const updated = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value && value !== "last_seen") updated.set(key, value);
      else updated.delete(key);
    }
    setParams(updated);
  };

  const filters = { q, errorType, sort, from, to };
  return (
    <div className="space-y-4">
      <Filters
        key={`${q}|${errorType}|${sort}`}
        initial={{ q, error_type: errorType, sort }}
        onApply={apply}
      />
      <Groups key={JSON.stringify(filters)} project={project} {...filters} />
    </div>
  );
}

function Filters({
  initial,
  onApply,
}: {
  initial: { q: string; error_type: string; sort: string };
  onApply: (v: { q: string; error_type: string; sort: string }) => void;
}) {
  const [draft, setDraft] = useState(initial);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onApply(draft);
  };
  return (
    <Card>
      <form
        onSubmit={submit}
        aria-label="Error filters"
        className="grid items-end gap-3 sm:grid-cols-4"
      >
        <FormField
          label="Message contains"
          value={draft.q}
          maxLength={200}
          onChange={(e) => setDraft({ ...draft, q: e.target.value })}
        />
        <FormField
          label="Error type"
          value={draft.error_type}
          maxLength={200}
          onChange={(e) => setDraft({ ...draft, error_type: e.target.value })}
        />
        <SelectField
          label="Sort by"
          value={draft.sort}
          onChange={(e) => setDraft({ ...draft, sort: e.target.value })}
          options={[
            { value: "last_seen", label: "Last seen" },
            { value: "first_seen", label: "First seen" },
            { value: "count", label: "Occurrences" },
          ]}
        />
        <div>
          <Button type="submit">Apply</Button>
        </div>
      </form>
    </Card>
  );
}

function Groups({
  project,
  q,
  errorType,
  sort,
  from,
  to,
}: {
  project: Project;
  q: string;
  errorType: string;
  sort: string;
  from: string;
  to: string;
}) {
  const search = useGlobalSearch();
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: queryKeys.errors(project.id, "groups", q, errorType, sort, from, to, offset),
    queryFn: ({ signal }) =>
      telemetryApi.errorGroups(
        project.id,
        {
          from,
          to,
          q: q || undefined,
          error_type: errorType || undefined,
          sort,
          limit: PAGE_SIZE,
          offset,
        },
        signal,
      ),
  });

  const columns: Column<ErrorGroup>[] = [
    {
      key: "type",
      header: "Error",
      className: "whitespace-normal",
      cell: (g) => (
        <>
          <Link
            to={`/errors/${encodeURIComponent(g.fingerprint)}${search}`}
            className="font-medium text-indigo-600 underline"
          >
            {g.error_type}
          </Link>
          <p className="max-w-md break-words text-slate-500">{g.sample_message ?? UNKNOWN}</p>
        </>
      ),
    },
    { key: "count", header: "Occurrences", align: "right", cell: (g) => formatNumber(g.count) },
    {
      key: "traces",
      header: "Traces affected",
      align: "right",
      cell: (g) => formatNumber(g.affected_traces),
    },
    { key: "first", header: "First seen", cell: (g) => formatDateTime(g.first_seen) },
    { key: "last", header: "Last seen", cell: (g) => formatDateTime(g.last_seen) },
    {
      key: "latest",
      header: "Latest trace",
      cell: (g) =>
        g.sample_trace_ids[0] ? (
          <Link
            to={`/traces/${g.sample_trace_ids[0]}${search}`}
            className="text-indigo-600 underline"
          >
            Open
          </Link>
        ) : (
          UNKNOWN
        ),
    },
  ];

  return (
    <Card>
      <QueryBoundary query={query} errorTitle="Couldn't load errors">
        {(data) => (
          <DataTable
            caption="Error groups"
            columns={columns}
            rows={data.items}
            rowKey={(g) => g.fingerprint}
            empty={<EmptyState description="No errors match this time range and filters." />}
            pagination={{
              total: data.total,
              limit: PAGE_SIZE,
              offset,
              onOffsetChange: setOffset,
            }}
          />
        )}
      </QueryBoundary>
    </Card>
  );
}

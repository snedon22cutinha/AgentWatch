import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { queryKeys } from "@/api/queryKeys";
import { telemetryApi } from "@/api/telemetry";
import { ProjectGate } from "@/components/layout/ProjectGate";
import { ErrorBlock } from "@/components/traces/Details";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { useGlobalSearch } from "@/hooks/useGlobalSearch";
import { formatDateTime } from "@/lib/format";
import type { Project } from "@/types/project";

const PAGE_SIZE = 20;

export function ErrorDetailPage() {
  const search = useGlobalSearch();
  const { fingerprint = "" } = useParams();
  return (
    <div className="space-y-4">
      <Link to={`/errors${search}`} className="text-sm text-indigo-600 underline">
        ← All errors
      </Link>
      <PageHeader title="Error occurrences" description="Every occurrence, across all time." />
      <ProjectGate>
        {(project) => <Occurrences project={project} fingerprint={fingerprint} />}
      </ProjectGate>
    </div>
  );
}

function Occurrences({ project, fingerprint }: { project: Project; fingerprint: string }) {
  const search = useGlobalSearch();
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: queryKeys.errors(project.id, "occurrences", fingerprint, offset),
    queryFn: ({ signal }) =>
      telemetryApi.errorOccurrences(project.id, fingerprint, { limit: PAGE_SIZE, offset }, signal),
  });

  return (
    <QueryBoundary
      query={query}
      isEmpty={(d) => d.total === 0}
      empty={
        <Card>
          <EmptyState description="This error has no occurrences in this project." />
        </Card>
      }
    >
      {(data) => (
        <div className="space-y-3">
          {data.items.map((o) => (
            <Card
              key={o.id}
              title={`${formatDateTime(o.occurred_at)}${o.span_name ? ` · ${o.span_name}` : ""}`}
              actions={
                o.trace_id ? (
                  <Link
                    to={traceLink(o.trace_id, o.span_id, search)}
                    className="text-sm text-indigo-600 underline"
                  >
                    View trace
                  </Link>
                ) : null
              }
            >
              <ErrorBlock error={o} />
            </Card>
          ))}
          <Pagination
            total={data.total}
            limit={PAGE_SIZE}
            offset={offset}
            onOffsetChange={setOffset}
          />
        </div>
      )}
    </QueryBoundary>
  );
}

/** Link to a trace with the failing span selected. */
function traceLink(traceId: string, spanId: string | null, search: string): string {
  const params = new URLSearchParams(search);
  if (spanId) params.set("span", spanId);
  const qs = params.toString();
  return `/traces/${traceId}${qs ? `?${qs}` : ""}`;
}

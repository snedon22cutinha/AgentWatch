import { useQuery } from "@tanstack/react-query";

import { analyticsApi } from "@/api/analytics";
import { queryKeys } from "@/api/queryKeys";
import { ProjectGate } from "@/components/layout/ProjectGate";
import { Card } from "@/components/ui/Card";
import { DataTable, type Column } from "@/components/ui/DataTable";
import { EmptyState } from "@/components/ui/EmptyState";
import { PageHeader } from "@/components/ui/PageHeader";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { useTimeRange } from "@/hooks/useTimeRange";
import { formatDuration, formatNumber, formatPercent, UNKNOWN } from "@/lib/format";
import type { BreakdownRow } from "@/types/analytics";
import type { Project } from "@/types/project";

export function ToolsPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Tools & APIs" description="Calls made by tool and API spans." />
      <ProjectGate>{(project) => <Tools project={project} />}</ProjectGate>
    </div>
  );
}

const columns: Column<BreakdownRow>[] = [
  { key: "name", header: "Name", cell: (r) => r.key ?? UNKNOWN },
  { key: "kind", header: "Kind", cell: (r) => r.kind ?? UNKNOWN },
  { key: "count", header: "Calls", align: "right", cell: (r) => formatNumber(r.count) },
  { key: "errors", header: "Failures", align: "right", cell: (r) => formatNumber(r.error_count) },
  { key: "rate", header: "Failure rate", align: "right", cell: (r) => formatPercent(r.error_rate) },
  { key: "avg", header: "Average", align: "right", cell: (r) => formatDuration(r.avg_ms) },
  { key: "p50", header: "p50", align: "right", cell: (r) => formatDuration(r.p50_ms) },
  { key: "p95", header: "p95", align: "right", cell: (r) => formatDuration(r.p95_ms) },
  { key: "max", header: "Max", align: "right", cell: (r) => formatDuration(r.max_ms) },
];

function Tools({ project }: { project: Project }) {
  const { from, to } = useTimeRange();
  const query = useQuery({
    queryKey: queryKeys.analytics(project.id, "breakdown", "tool", from, to),
    queryFn: ({ signal }) => analyticsApi.breakdown(project.id, { from, to }, "tool", signal),
  });
  return (
    <Card>
      <QueryBoundary query={query}>
        {(data) => (
          <>
            <DataTable
              caption="Tool and API calls"
              columns={columns}
              rows={data.items}
              rowKey={(r) => JSON.stringify([r.key, r.kind])}
              empty={<EmptyState description="No tool or API spans in this time range." />}
            />
            {data.items.length === 100 ? (
              <p className="px-3 pt-2 text-xs text-slate-500">Showing the 100 busiest.</p>
            ) : null}
          </>
        )}
      </QueryBoundary>
    </Card>
  );
}

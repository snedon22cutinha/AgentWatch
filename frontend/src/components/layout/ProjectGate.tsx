import type { ReactNode } from "react";
import { Link } from "react-router";

import { useCurrentProject } from "@/hooks/useCurrentProject";
import { useGlobalSearch } from "@/hooks/useGlobalSearch";
import type { Project } from "@/types/project";

import { Card } from "../ui/Card";
import { EmptyState } from "../ui/EmptyState";
import { ErrorState } from "../ui/ErrorState";
import { LoadingState } from "../ui/LoadingState";

/**
 * Renders a page once a project is selected. The subtree is keyed by project, so local state
 * (pagination, selections, a newly created key) never carries over to another project.
 */
export function ProjectGate({ children }: { children: (project: Project) => ReactNode }) {
  const { project, query } = useCurrentProject();
  const search = useGlobalSearch();

  if (query.isPending) return <LoadingState label="Loading projects…" />;
  if (query.isError) {
    return (
      <ErrorState
        title="Couldn't load your projects"
        error={query.error}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (!project) {
    return (
      <Card>
        <EmptyState
          title="No projects yet"
          description="Create a project in Settings, then send telemetry with the SDK."
          action={
            <Link to={`/settings${search}`} className="text-sm text-accent-600 underline">
              Go to Settings
            </Link>
          }
        />
      </Card>
    );
  }
  return <div key={project.id}>{children(project)}</div>;
}

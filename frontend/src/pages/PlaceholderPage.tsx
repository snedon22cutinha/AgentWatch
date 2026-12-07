import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { useCurrentProject } from "@/hooks/useCurrentProject";

/**
 * Stand-in for the Phase 9 dashboard pages. It shows no metrics: only the selected project and a
 * note that the view isn't built yet.
 */
export function PlaceholderPage({ title }: { title: string }) {
  const { project, query } = useCurrentProject();
  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold text-slate-900">{title}</h1>
      <Card>
        {query.isSuccess && !project ? (
          <EmptyState
            title="No projects yet"
            description="Create a project through the API (POST /api/v1/projects) and send telemetry with the SDK. Project management arrives with the Settings page."
          />
        ) : (
          <EmptyState
            title="This view is not available yet"
            description={
              project
                ? `The ${title} view for “${project.name}” is coming in the next release.`
                : "This view is coming in the next release."
            }
          />
        )}
      </Card>
    </div>
  );
}

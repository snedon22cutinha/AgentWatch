import { useCurrentProject } from "@/hooks/useCurrentProject";

import { Spinner } from "../ui/Spinner";

export function ProjectSwitcher() {
  const { project, projects, query, selectProject } = useCurrentProject();

  if (query.isPending) return <Spinner label="Loading projects" />;
  if (query.isError) {
    return (
      <button
        type="button"
        onClick={() => void query.refetch()}
        className="text-sm text-red-600 underline"
      >
        Couldn't load projects — retry
      </button>
    );
  }
  if (projects.length === 0) return <span className="text-sm text-slate-500">No projects yet</span>;

  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="sr-only">Project</span>
      <select
        value={project?.id ?? ""}
        onChange={(e) => selectProject(e.target.value)}
        className="max-w-[16rem] rounded-md border-0 py-1.5 pl-2 pr-8 text-sm text-slate-900 ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600"
      >
        {projects.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
            {p.is_demo ? " (demo)" : ""}
            {p.role === "viewer" ? " (view only)" : ""}
          </option>
        ))}
      </select>
    </label>
  );
}

import { useCallback, useEffect } from "react";
import { useSearchParams } from "react-router";

import type { Project } from "@/types/project";

import { useProjects } from "./useProjects";

export const PROJECT_PARAM = "project";
const LAST_PROJECT_KEY = "agentwatch.lastProject";

function readLastProject(): string | null {
  try {
    return window.localStorage.getItem(LAST_PROJECT_KEY);
  } catch {
    return null;
  }
}

function writeLastProject(id: string): void {
  try {
    window.localStorage.setItem(LAST_PROJECT_KEY, id);
  } catch {
    /* storage unavailable: selection still lives in the URL */
  }
}

/**
 * The selected project, from `?project=<id>`. Falls back to the last used project, then the
 * first one, and writes the choice back to the URL so links stay shareable.
 */
export function useCurrentProject() {
  const projectsQuery = useProjects();
  const [params, setParams] = useSearchParams();
  const requestedId = params.get(PROJECT_PARAM);
  const projects = projectsQuery.data?.items;

  let project: Project | null = null;
  if (projects && projects.length > 0) {
    const lastId = readLastProject();
    project =
      projects.find((p) => p.id === requestedId) ??
      projects.find((p) => p.id === lastId) ??
      projects[0] ??
      null;
  }

  const selectProject = useCallback(
    (id: string) => {
      writeLastProject(id);
      setParams(
        (prev) => {
          const updated = new URLSearchParams(prev);
          updated.set(PROJECT_PARAM, id);
          return updated;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  // Normalise the URL when the param is missing or points at an unknown project.
  const resolvedId = project?.id ?? null;
  useEffect(() => {
    if (resolvedId && resolvedId !== requestedId) selectProject(resolvedId);
  }, [resolvedId, requestedId, selectProject]);

  return { project, projects: projects ?? [], query: projectsQuery, selectProject };
}

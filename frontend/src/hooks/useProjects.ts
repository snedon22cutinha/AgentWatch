import { useQuery } from "@tanstack/react-query";

import { projectsApi } from "@/api/projects";
import { queryKeys } from "@/api/queryKeys";

/** The signed-in user's projects (first page, up to the backend max of 100). */
export function useProjects() {
  return useQuery({
    queryKey: queryKeys.projects.list(),
    queryFn: ({ signal }) => projectsApi.list({}, signal),
  });
}

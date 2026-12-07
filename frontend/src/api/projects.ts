import type { Page } from "@/types/api";
import type { Member, Project } from "@/types/project";

import { apiRequest } from "./client";

/** Backend enforces limit ≤ 100. */
export const MAX_PAGE_LIMIT = 100;

export const projectsApi = {
  list: (params: { limit?: number; offset?: number } = {}, signal?: AbortSignal) =>
    apiRequest<Page<Project>>("/projects", {
      query: { limit: params.limit ?? MAX_PAGE_LIMIT, offset: params.offset ?? 0 },
      signal,
    }),

  get: (id: string, signal?: AbortSignal) =>
    apiRequest<Project>(`/projects/${encodeURIComponent(id)}`, { signal }),

  create: (body: { name: string; description: string | null }) =>
    apiRequest<Project>("/projects", { method: "POST", body }),

  update: (
    id: string,
    body: { name?: string; description?: string | null; retention_days?: number | null },
  ) => apiRequest<Project>(`/projects/${encodeURIComponent(id)}`, { method: "PATCH", body }),

  remove: (id: string) =>
    apiRequest<undefined>(`/projects/${encodeURIComponent(id)}`, { method: "DELETE" }),

  members: (id: string, signal?: AbortSignal) =>
    apiRequest<Member[]>(`/projects/${encodeURIComponent(id)}/members`, { signal }),

  addMember: (id: string, email: string) =>
    apiRequest<Member>(`/projects/${encodeURIComponent(id)}/members`, {
      method: "POST",
      body: { email },
    }),

  removeMember: (id: string, userId: string) =>
    apiRequest<undefined>(
      `/projects/${encodeURIComponent(id)}/members/${encodeURIComponent(userId)}`,
      { method: "DELETE" },
    ),
};

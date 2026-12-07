/** Central query-key factory so invalidation stays consistent. */
export const queryKeys = {
  auth: {
    me: ["auth", "me"] as const,
  },
  projects: {
    all: ["projects"] as const,
    list: () => ["projects", "list"] as const,
    detail: (id: string) => ["projects", "detail", id] as const,
  },
  /** Everything below is keyed by project id second, so a project can be invalidated. */
  analytics: (projectId: string, ...rest: unknown[]) => ["analytics", projectId, ...rest] as const,
  traces: (projectId: string, ...rest: unknown[]) => ["traces", projectId, ...rest] as const,
  trace: (traceId: string) => ["trace", traceId] as const,
  errors: (projectId: string, ...rest: unknown[]) => ["errors", projectId, ...rest] as const,
  apiKeys: (projectId: string, ...rest: unknown[]) => ["apiKeys", projectId, ...rest] as const,
  members: (projectId: string) => ["members", projectId] as const,
  pricing: (projectId: string, ...rest: unknown[]) => ["pricing", projectId, ...rest] as const,
};

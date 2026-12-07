import type { Page } from "@/types/api";
import type {
  CursorPage,
  ErrorGroup,
  ErrorOccurrence,
  TraceDetail,
  TraceListItem,
} from "@/types/telemetry";

import { apiRequest, type QueryParams } from "./client";

const project = (id: string) => `/projects/${encodeURIComponent(id)}`;

export const telemetryApi = {
  traces: (projectId: string, query: QueryParams, signal?: AbortSignal) =>
    apiRequest<CursorPage<TraceListItem>>(`${project(projectId)}/traces`, { query, signal }),

  trace: (traceId: string, signal?: AbortSignal) =>
    apiRequest<TraceDetail>(`/traces/${encodeURIComponent(traceId)}`, { signal }),

  errorGroups: (projectId: string, query: QueryParams, signal?: AbortSignal) =>
    apiRequest<Page<ErrorGroup>>(`${project(projectId)}/errors`, { query, signal }),

  errorOccurrences: (
    projectId: string,
    fingerprint: string,
    query: { limit: number; offset: number },
    signal?: AbortSignal,
  ) =>
    apiRequest<Page<ErrorOccurrence>>(
      `${project(projectId)}/errors/${encodeURIComponent(fingerprint)}`,
      { query, signal },
    ),
};

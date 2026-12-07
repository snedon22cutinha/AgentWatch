import type {
  AnalyticsSummary,
  Breakdown,
  Dimension,
  Interval,
  LowScore,
  Metric,
  QualityResponse,
  TimeSeries,
} from "@/types/analytics";
import type { Page } from "@/types/api";

import { apiRequest } from "./client";

export interface TimeWindow {
  from: string;
  to: string;
}

const base = (projectId: string) => `/projects/${encodeURIComponent(projectId)}/analytics`;
const range = (w: TimeWindow) => ({ from: w.from, to: w.to });

export const analyticsApi = {
  summary: (projectId: string, w: TimeWindow, signal?: AbortSignal) =>
    apiRequest<AnalyticsSummary>(`${base(projectId)}/summary`, { query: range(w), signal }),

  timeseries: (
    projectId: string,
    w: TimeWindow,
    params: { metric: Metric; interval: Interval; model?: string; provider?: string },
    signal?: AbortSignal,
  ) =>
    apiRequest<TimeSeries>(`${base(projectId)}/timeseries`, {
      query: { ...range(w), ...params },
      signal,
    }),

  breakdown: (projectId: string, w: TimeWindow, by: Breakdown["by"], signal?: AbortSignal) =>
    apiRequest<Breakdown>(`${base(projectId)}/breakdown`, {
      query: { ...range(w), by, limit: 100 },
      signal,
    }),

  quality: (projectId: string, w: TimeWindow, interval: Interval, signal?: AbortSignal) =>
    apiRequest<QualityResponse>(`${base(projectId)}/quality`, {
      query: { ...range(w), interval },
      signal,
    }),

  lowScores: (
    projectId: string,
    w: TimeWindow,
    params: { max_score: number; dimension?: Dimension; limit: number; offset: number },
    signal?: AbortSignal,
  ) =>
    apiRequest<Page<LowScore>>(`${base(projectId)}/quality/low-scores`, {
      query: { ...range(w), ...params },
      signal,
    }),
};

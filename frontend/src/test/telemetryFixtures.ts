/** Test-only response fixtures. Never imported by application code. */

import type { AnalyticsSummary } from "@/types/analytics";
import type { Span, TraceDetail, TraceListItem } from "@/types/telemetry";

export function makeSpan(overrides: Partial<Span> = {}): Span {
  return {
    id: "span-1",
    external_span_id: "s1",
    parent_span_id: null,
    depth: 0,
    offset_ms: 0,
    name: "agent run",
    kind: "agent",
    status: "ok",
    started_at: "2026-12-07T10:00:00Z",
    duration_ms: 100,
    provider: null,
    model: null,
    input_tokens: null,
    output_tokens: null,
    total_tokens: null,
    cached_input_tokens: null,
    reasoning_tokens: null,
    reported_cost_usd: null,
    estimated_cost_usd: null,
    cost_status: null,
    pricing_version: null,
    input: null,
    output: null,
    attributes: {},
    error: null,
    evaluations: [],
    ...overrides,
  };
}

export function makeTrace(overrides: Partial<TraceListItem> = {}): TraceListItem {
  return {
    id: "trace-1",
    external_trace_id: "t1",
    name: "answer question",
    agent: null,
    status: "success",
    started_at: "2026-12-07T10:00:00Z",
    ended_at: "2026-12-07T10:00:01Z",
    duration_ms: 1000,
    total_input_tokens: null,
    total_output_tokens: null,
    total_estimated_cost_usd: null,
    error_count: 0,
    span_count: 1,
    models: [],
    user_identifier: null,
    session_identifier: null,
    attributes: {},
    llm_spans: 0,
    llm_spans_without_usage: 0,
    llm_spans_without_price: 0,
    cost_complete: false,
    ...overrides,
  };
}

export function makeTraceDetail(spans: Span[]): TraceDetail {
  return {
    ...makeTrace(),
    input: null,
    output: null,
    error: null,
    spans,
    spans_truncated: false,
    evaluations: [],
  };
}

export const emptySummary: AnalyticsSummary = {
  traces: { total: 0, success: 0, error: 0, running: 0, success_rate: null },
  span_errors: 0,
  latency: { count: 0, avg_ms: null, p50_ms: null, p95_ms: null, p99_ms: null, max_ms: null },
  tokens: {
    input_tokens: null,
    output_tokens: null,
    total_tokens: null,
    cached_input_tokens: null,
    reasoning_tokens: null,
  },
  cost: {
    estimated_cost_usd: null,
    reported_cost_usd: null,
    estimated_spans: 0,
    no_pricing_spans: 0,
    no_usage_spans: 0,
    reported_cost_spans: 0,
  },
  unknown_cost_spans: 0,
  quality: [],
};

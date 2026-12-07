/** Mirrors backend `app/schemas/query.py`. Money fields are decimal strings. */

import type { CostStatus, SpanStatus, TraceStatus } from "./status";

export interface CursorPage<T> {
  items: T[];
  next_cursor: string | null;
  limit: number;
  total: number | null;
}

export interface TraceListItem {
  id: string;
  external_trace_id: string;
  name: string;
  agent: { id: string; name: string } | null;
  status: TraceStatus;
  started_at: string;
  ended_at: string | null;
  duration_ms: number | null;
  total_input_tokens: number | null;
  total_output_tokens: number | null;
  total_estimated_cost_usd: string | null;
  error_count: number;
  span_count: number;
  models: string[];
  user_identifier: string | null;
  session_identifier: string | null;
  attributes: Record<string, unknown>;
  llm_spans: number;
  llm_spans_without_usage: number;
  llm_spans_without_price: number;
  cost_complete: boolean;
}

export interface ErrorInfo {
  error_type: string;
  message: string | null;
  stack_trace: string | null;
  occurred_at: string;
}

export interface Evaluation {
  id: string;
  span_id: string | null;
  dimension: string;
  score: number | null;
  rationale: string | null;
  evaluator: string;
  evaluator_version: string;
  status: string;
  error: string | null;
}

export interface Span {
  id: string;
  external_span_id: string;
  parent_span_id: string | null;
  depth: number;
  offset_ms: number;
  name: string;
  kind: string;
  status: SpanStatus;
  started_at: string;
  duration_ms: number | null;
  provider: string | null;
  model: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  cached_input_tokens: number | null;
  reasoning_tokens: number | null;
  reported_cost_usd: string | null;
  estimated_cost_usd: string | null;
  cost_status: CostStatus | null;
  pricing_version: number | null;
  input: string | null;
  output: string | null;
  attributes: Record<string, unknown>;
  error: ErrorInfo | null;
  evaluations: Evaluation[];
}

export interface TraceDetail extends TraceListItem {
  input: string | null;
  output: string | null;
  error: ErrorInfo | null;
  spans: Span[];
  spans_truncated: boolean;
  evaluations: Evaluation[];
}

export interface ErrorGroup {
  fingerprint: string;
  error_type: string;
  sample_message: string | null;
  count: number;
  affected_traces: number;
  first_seen: string;
  last_seen: string;
  sample_trace_ids: string[];
}

export interface ErrorOccurrence {
  id: string;
  trace_id: string | null;
  span_id: string | null;
  span_name: string | null;
  span_kind: string | null;
  error_type: string;
  message: string | null;
  stack_trace: string | null;
  occurred_at: string;
}

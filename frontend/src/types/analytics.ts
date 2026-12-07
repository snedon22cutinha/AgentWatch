/** Mirrors backend `app/schemas/analytics.py` and `app/schemas/metrics.py`. */

export interface TraceCounts {
  total: number;
  success: number;
  error: number;
  running: number;
  success_rate: number | null;
}

export const DIMENSIONS = [
  "relevance",
  "clarity",
  "completeness",
  "instruction_following",
] as const;
export type Dimension = (typeof DIMENSIONS)[number];

export const DIMENSION_LABELS: Record<Dimension, string> = {
  relevance: "Relevance",
  clarity: "Clarity",
  completeness: "Completeness",
  instruction_following: "Instruction following",
};

export interface DimensionScore {
  dimension: Dimension;
  avg_score: number | null;
  count: number;
}

export interface AnalyticsSummary {
  traces: TraceCounts;
  span_errors: number;
  latency: {
    count: number;
    avg_ms: number | null;
    p50_ms: number | null;
    p95_ms: number | null;
    p99_ms: number | null;
    max_ms: number | null;
  };
  tokens: {
    input_tokens: number | null;
    output_tokens: number | null;
    total_tokens: number | null;
    cached_input_tokens: number | null;
    reasoning_tokens: number | null;
  };
  cost: {
    /** Decimal strings. */
    estimated_cost_usd: string | null;
    reported_cost_usd: string | null;
    estimated_spans: number;
    no_pricing_spans: number;
    no_usage_spans: number;
    reported_cost_spans: number;
  };
  unknown_cost_spans: number;
  quality: DimensionScore[];
}

export type Metric = "traces" | "errors" | "success_rate" | "latency_p95" | "tokens" | "cost";
export type Interval = "hour" | "day" | "week";

export interface TimeSeries {
  metric: Metric;
  interval: Interval;
  unit: string;
  points: { bucket_start: string; value: number | null }[];
}

export interface BreakdownRow {
  key: string | null;
  provider: string | null;
  kind: string | null;
  count: number;
  error_count: number;
  error_rate: number | null;
  avg_ms: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
  max_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  estimated_cost_usd: number | null;
  reported_cost_usd: number | null;
  no_pricing_spans: number;
  no_usage_spans: number;
}

export interface Breakdown {
  by: "model" | "span_name" | "tool" | "status";
  items: BreakdownRow[];
}

export interface QualityResponse {
  window: { start: string; end: string };
  interval: Interval;
  overall: DimensionScore[];
  timeseries: { bucket_start: string; dimension: Dimension; avg_score: number; count: number }[];
  by_model: {
    provider: string | null;
    model: string | null;
    dimension: Dimension;
    avg_score: number;
    count: number;
  }[];
}

export interface LowScore {
  evaluation_id: string;
  trace_id: string | null;
  trace_name: string | null;
  span_id: string | null;
  span_name: string | null;
  provider: string | null;
  model: string | null;
  dimension: Dimension;
  score: number;
  rationale: string | null;
  evaluator_version: string;
  occurred_at: string;
}

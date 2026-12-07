/** Mirrors backend `app/models/enums.py`. */

export type TraceStatus = "running" | "success" | "error";
export type SpanStatus = "ok" | "error";
export type EvaluationRunStatus = "pending" | "running" | "completed" | "failed";
export type CostStatus = "estimated" | "no_usage" | "no_pricing";

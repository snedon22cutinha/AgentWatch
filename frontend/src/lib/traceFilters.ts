/** Trace list filters, kept in the URL so a filtered view can be shared and reloaded. */

export const TRACE_SORTS = [
  { value: "started_at", label: "Start time" },
  { value: "duration_ms", label: "Duration" },
  { value: "cost", label: "Estimated cost" },
  { value: "error_count", label: "Error count" },
  { value: "name", label: "Name" },
] as const;

export interface TraceFilters {
  status: "" | "success" | "error" | "running";
  name: string;
  model: string;
  hasError: boolean;
  minDurationMs: string;
  sort: (typeof TRACE_SORTS)[number]["value"];
  order: "asc" | "desc";
}

const STATUSES = ["success", "error", "running"] as const;

export function parseTraceFilters(params: URLSearchParams): TraceFilters {
  const status = params.get("status");
  const sort = params.get("sort");
  const min = params.get("min_ms") ?? "";
  return {
    status: STATUSES.find((s) => s === status) ?? "",
    name: (params.get("name") ?? "").slice(0, 200),
    model: (params.get("model") ?? "").slice(0, 160),
    hasError: params.get("has_error") === "true",
    minDurationMs: min !== "" && Number.isFinite(Number(min)) && Number(min) >= 0 ? min : "",
    sort: TRACE_SORTS.find((s) => s.value === sort)?.value ?? "started_at",
    order: params.get("order") === "asc" ? "asc" : "desc",
  };
}

const URL_KEYS = ["status", "name", "model", "has_error", "min_ms", "sort", "order"] as const;

/** Write filters into a copy of `params`, omitting defaults and keeping unrelated params. */
export function writeTraceFilters(params: URLSearchParams, f: TraceFilters): URLSearchParams {
  const out = new URLSearchParams(params);
  for (const key of URL_KEYS) out.delete(key);
  if (f.status) out.set("status", f.status);
  if (f.name.trim()) out.set("name", f.name.trim());
  if (f.model.trim()) out.set("model", f.model.trim());
  if (f.hasError) out.set("has_error", "true");
  if (f.minDurationMs) out.set("min_ms", f.minDurationMs);
  if (f.sort !== "started_at") out.set("sort", f.sort);
  if (f.order !== "desc") out.set("order", f.order);
  return out;
}

/** Backend query parameters for these filters. */
export function traceQuery(f: TraceFilters) {
  return {
    status: f.status || undefined,
    name: f.name || undefined,
    model: f.model || undefined,
    has_error: f.hasError || undefined,
    min_duration_ms: f.minDurationMs ? Number(f.minDurationMs) : undefined,
    sort: f.sort,
    order: f.order,
  };
}

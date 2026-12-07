/** Global time range, kept in the URL (?range=24h) so views are shareable and reload-safe. */

export const TIME_RANGE_PRESETS = [
  { value: "1h", label: "Last hour", ms: 60 * 60 * 1000 },
  { value: "24h", label: "Last 24 hours", ms: 24 * 60 * 60 * 1000 },
  { value: "7d", label: "Last 7 days", ms: 7 * 24 * 60 * 60 * 1000 },
  { value: "30d", label: "Last 30 days", ms: 30 * 24 * 60 * 60 * 1000 },
  { value: "90d", label: "Last 90 days", ms: 90 * 24 * 60 * 60 * 1000 },
] as const;

export type TimeRangePreset = (typeof TIME_RANGE_PRESETS)[number]["value"];

export const DEFAULT_TIME_RANGE: TimeRangePreset = "24h";
export const TIME_RANGE_PARAM = "range";

export function isTimeRangePreset(value: unknown): value is TimeRangePreset {
  return TIME_RANGE_PRESETS.some((p) => p.value === value);
}

export function parseTimeRange(value: string | null): TimeRangePreset {
  return isTimeRangePreset(value) ? value : DEFAULT_TIME_RANGE;
}

export interface ResolvedTimeRange {
  preset: TimeRangePreset;
  /** ISO-8601 UTC, for the backend `from` / `to` query params. */
  from: string;
  to: string;
}

/**
 * Resolve a preset to absolute bounds. `now` is rounded down to the minute so repeated renders
 * produce the same query key (and cache entry) within a minute.
 */
export function resolveTimeRange(
  preset: TimeRangePreset,
  now: number = Date.now(),
): ResolvedTimeRange {
  const end = Math.floor(now / 60_000) * 60_000;
  const def = TIME_RANGE_PRESETS.find((p) => p.value === preset) ?? TIME_RANGE_PRESETS[1];
  return {
    preset,
    from: new Date(end - def.ms).toISOString(),
    to: new Date(end).toISOString(),
  };
}

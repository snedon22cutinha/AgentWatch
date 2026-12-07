import type { Interval, QualityResponse } from "@/types/analytics";
import { DIMENSIONS, type Dimension } from "@/types/analytics";

import type { TimeRangePreset } from "./timeRange";

export function intervalFor(preset: TimeRangePreset): Interval {
  if (preset === "1h" || preset === "24h") return "hour";
  return preset === "90d" ? "week" : "day";
}

const HOUR = 3_600_000;
const STEP: Record<Interval, number> = { hour: HOUR, day: 24 * HOUR, week: 7 * 24 * HOUR };

/** UTC bucket start, matching the backend (ISO weeks start on Monday). */
export function floorBucket(time: number, interval: Interval): number {
  const d = new Date(time);
  if (interval === "hour") d.setUTCMinutes(0, 0, 0);
  else d.setUTCHours(0, 0, 0, 0);
  if (interval === "week") d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  return d.getTime();
}

export function bucketStarts(start: string, end: string, interval: Interval): number[] {
  const out: number[] = [];
  for (let t = floorBucket(Date.parse(start), interval); t < Date.parse(end); t += STEP[interval]) {
    out.push(t);
  }
  return out;
}

export type ChartRow = { t: string } & Record<string, number | null | string>;

/**
 * The quality API returns only buckets that have evaluations. Spread them over every bucket of
 * the window so time is to scale; buckets without scores stay null (a gap, never 0).
 */
export function qualityRows(data: QualityResponse): ChartRow[] {
  const scores = new Map<string, number>();
  for (const p of data.timeseries) {
    scores.set(`${Date.parse(p.bucket_start)}|${p.dimension}`, p.avg_score);
  }
  return bucketStarts(data.window.start, data.window.end, data.interval).map((t) => {
    const row: ChartRow = { t: new Date(t).toISOString() };
    for (const d of DIMENSIONS) row[d] = scores.get(`${t}|${d}`) ?? null;
    return row;
  });
}

export interface ModelQualityRow {
  provider: string | null;
  model: string | null;
  scores: Partial<Record<Dimension, { avg: number; count: number }>>;
}

/** One row per provider+model with a column per dimension. */
export function pivotByModel(rows: QualityResponse["by_model"]): ModelQualityRow[] {
  const out = new Map<string, ModelQualityRow>();
  for (const r of rows) {
    const key = JSON.stringify([r.provider, r.model]);
    const row = out.get(key) ?? { provider: r.provider, model: r.model, scores: {} };
    row.scores[r.dimension] = { avg: r.avg_score, count: r.count };
    out.set(key, row);
  }
  return [...out.values()];
}

/** Count-weighted mean over the dimensions that have scores; null when nothing was scored. */
export function overallQuality(scores: { avg_score: number | null; count: number }[]): {
  avg: number | null;
  count: number;
} {
  let sum = 0;
  let count = 0;
  for (const s of scores) {
    if (s.avg_score === null) continue;
    sum += s.avg_score * s.count;
    count += s.count;
  }
  return { avg: count ? sum / count : null, count };
}

import type { Interval } from "@/types/analytics";

/** Daily and weekly buckets are UTC days, so label them in UTC; hours are shown locally. */
export function formatBucket(iso: string, interval: Interval = "hour"): string {
  return new Date(iso).toLocaleString(
    "en-US",
    interval === "hour"
      ? { month: "short", day: "numeric", hour: "2-digit" }
      : { month: "short", day: "numeric", timeZone: "UTC" },
  );
}

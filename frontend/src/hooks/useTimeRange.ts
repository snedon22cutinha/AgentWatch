import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";

import {
  parseTimeRange,
  resolveTimeRange,
  TIME_RANGE_PARAM,
  type ResolvedTimeRange,
  type TimeRangePreset,
} from "@/lib/timeRange";

/** Global time range from the `?range=` URL param. */
export function useTimeRange(): ResolvedTimeRange & { setPreset: (p: TimeRangePreset) => void } {
  const [params, setParams] = useSearchParams();
  const preset = parseTimeRange(params.get(TIME_RANGE_PARAM));
  // Re-resolved once per minute at most (resolveTimeRange rounds `now`).
  const minute = Math.floor(Date.now() / 60_000);
  const resolved = useMemo(() => resolveTimeRange(preset, minute * 60_000), [preset, minute]);

  const setPreset = useCallback(
    (next: TimeRangePreset) => {
      setParams(
        (prev) => {
          const updated = new URLSearchParams(prev);
          updated.set(TIME_RANGE_PARAM, next);
          return updated;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  return { ...resolved, setPreset };
}

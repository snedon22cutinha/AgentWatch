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
  // Resolved when a page mounts or the preset changes, so query keys (and pagination) stay put
  // while the page is open. `now` is rounded *up* to the minute so just-ingested data is included.
  const resolved = useMemo(() => resolveTimeRange(preset, Date.now() + 59_999), [preset]);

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

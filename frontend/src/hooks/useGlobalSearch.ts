import { useSearchParams } from "react-router";

import { TIME_RANGE_PARAM } from "@/lib/timeRange";

import { PROJECT_PARAM } from "./useCurrentProject";

const GLOBAL_PARAMS = [PROJECT_PARAM, TIME_RANGE_PARAM] as const;

/** Query string carrying the global selections (project, time range) across navigation. */
export function useGlobalSearch(): string {
  const [params] = useSearchParams();
  const kept = new URLSearchParams();
  for (const key of GLOBAL_PARAMS) {
    const value = params.get(key);
    if (value) kept.set(key, value);
  }
  const qs = kept.toString();
  return qs ? `?${qs}` : "";
}

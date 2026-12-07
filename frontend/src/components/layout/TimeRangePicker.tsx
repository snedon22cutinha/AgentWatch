import { useTimeRange } from "@/hooks/useTimeRange";
import { isTimeRangePreset, TIME_RANGE_PRESETS } from "@/lib/timeRange";

export function TimeRangePicker() {
  const { preset, setPreset } = useTimeRange();
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="sr-only">Time range</span>
      <select
        value={preset}
        onChange={(e) => {
          if (isTimeRangePreset(e.target.value)) setPreset(e.target.value);
        }}
        className="rounded-md border-0 py-1.5 pl-2 pr-8 text-sm text-slate-900 ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600"
      >
        {TIME_RANGE_PRESETS.map((p) => (
          <option key={p.value} value={p.value}>
            {p.label}
          </option>
        ))}
      </select>
    </label>
  );
}

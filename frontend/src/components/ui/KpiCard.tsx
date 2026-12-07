import type { ReactNode } from "react";

import { UNKNOWN } from "@/lib/format";

import { Spinner } from "./Spinner";

/**
 * A single headline metric. Pass an already-formatted value; null/undefined renders as "—"
 * (unknown), never as 0.
 */
export function KpiCard({
  label,
  value,
  hint,
  loading = false,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  loading?: boolean;
}) {
  const display = value === null || value === undefined || value === "" ? UNKNOWN : value;
  return (
    <div className="bg-white px-4 py-3">
      <dt className="text-sm text-ink-500">{label}</dt>
      <dd className="mt-1 flex min-h-8 items-center text-2xl font-medium tabular-nums tracking-tight text-ink-900">
        {loading ? <Spinner label={`Loading ${label}`} /> : display}
      </dd>
      {hint && !loading ? <dd className="mt-1 text-xs text-ink-500">{hint}</dd> : null}
    </div>
  );
}

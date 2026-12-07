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
    <div className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-2 flex min-h-8 items-center text-2xl font-semibold text-slate-900">
        {loading ? <Spinner label={`Loading ${label}`} /> : display}
      </dd>
      {hint && !loading ? <dd className="mt-1 text-xs text-slate-500">{hint}</dd> : null}
    </div>
  );
}

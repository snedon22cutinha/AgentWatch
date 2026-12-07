import { cn } from "@/lib/cn";
import type { CostStatus, EvaluationRunStatus, SpanStatus, TraceStatus } from "@/types/status";

export type BadgeStatus = TraceStatus | SpanStatus | EvaluationRunStatus | CostStatus;

const STYLES: Record<BadgeStatus, { label: string; className: string }> = {
  success: { label: "Success", className: "bg-emerald-50 text-emerald-700 ring-emerald-600/20" },
  ok: { label: "OK", className: "bg-emerald-50 text-emerald-700 ring-emerald-600/20" },
  completed: {
    label: "Completed",
    className: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  },
  error: { label: "Error", className: "bg-red-50 text-red-700 ring-red-600/20" },
  failed: { label: "Failed", className: "bg-red-50 text-red-700 ring-red-600/20" },
  running: { label: "Running", className: "bg-sky-50 text-sky-700 ring-sky-600/20" },
  pending: { label: "Pending", className: "bg-slate-100 text-slate-600 ring-slate-500/20" },
  estimated: { label: "Estimated", className: "bg-slate-100 text-slate-600 ring-slate-500/20" },
  no_usage: { label: "No usage", className: "bg-amber-50 text-amber-700 ring-amber-600/20" },
  no_pricing: { label: "Unknown price", className: "bg-amber-50 text-amber-700 ring-amber-600/20" },
};

export function StatusBadge({
  status,
  className,
}: {
  /** A BadgeStatus; unknown values render with neutral styling. */
  status: string;
  className?: string;
}) {
  const style = (STYLES as Record<string, (typeof STYLES)[BadgeStatus] | undefined>)[status] ?? {
    label: status,
    className: "bg-slate-100 text-slate-600 ring-slate-500/20",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset",
        style.className,
        className,
      )}
    >
      {style.label}
    </span>
  );
}

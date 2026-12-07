import { cn } from "@/lib/cn";
import type { CostStatus, EvaluationRunStatus, SpanStatus, TraceStatus } from "@/types/status";

export type BadgeStatus = TraceStatus | SpanStatus | EvaluationRunStatus | CostStatus;

const STYLES: Record<BadgeStatus, { label: string; className: string }> = {
  success: { label: "Success", className: "text-emerald-600" },
  ok: { label: "OK", className: "text-emerald-600" },
  completed: {
    label: "Completed",
    className: "text-emerald-600",
  },
  error: { label: "Error", className: "text-red-600" },
  failed: { label: "Failed", className: "text-red-600" },
  running: { label: "Running", className: "text-accent-500" },
  pending: { label: "Pending", className: "text-ink-400" },
  estimated: { label: "Estimated", className: "text-ink-400" },
  no_usage: { label: "No usage", className: "text-amber-500" },
  no_pricing: { label: "Unknown price", className: "text-amber-500" },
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
    className: "text-ink-400",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap text-xs font-medium text-ink-700",
        className,
      )}
    >
      <span aria-hidden="true" className={cn("text-[9px] leading-none", style.className)}>
        ●
      </span>
      {style.label}
    </span>
  );
}

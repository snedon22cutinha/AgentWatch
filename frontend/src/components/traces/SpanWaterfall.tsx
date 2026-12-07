import { useState } from "react";

import { cn } from "@/lib/cn";
import { formatDuration } from "@/lib/format";
import { barGeometry, timelineLength, visibleSpans } from "@/lib/spanTree";
import type { Span } from "@/types/telemetry";

/** Span tree with a waterfall timeline. Click a span to inspect it. */
export function SpanWaterfall({
  spans,
  durationMs,
  selectedId,
  onSelect,
}: {
  spans: Span[];
  durationMs: number | null;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const total = timelineLength(spans, durationMs);

  const toggle = (id: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  return (
    <ul aria-label="Spans" className="divide-y divide-slate-100 text-sm">
      {visibleSpans(spans, collapsed).map(({ span, hasChildren }) => {
        const bar = barGeometry(span, total);
        const isError = span.status === "error";
        return (
          <li
            key={span.id}
            className={cn("flex items-center gap-2", span.id === selectedId && "bg-indigo-50")}
          >
            <div
              className="flex w-1/2 min-w-0 items-center gap-1"
              style={{ paddingLeft: `${Math.min(span.depth, 12)}rem` }}
            >
              {hasChildren ? (
                <button
                  type="button"
                  onClick={() => toggle(span.id)}
                  aria-expanded={!collapsed.has(span.id)}
                  aria-label={`Toggle children of ${span.name}`}
                  className="w-5 shrink-0 text-slate-500"
                >
                  {collapsed.has(span.id) ? "▸" : "▾"}
                </button>
              ) : (
                <span className="w-5 shrink-0" />
              )}
              <button
                type="button"
                onClick={() => onSelect(span.id)}
                aria-current={span.id === selectedId || undefined}
                className="flex min-w-0 flex-1 items-center gap-2 py-1.5 text-left"
              >
                <span className="rounded bg-slate-100 px-1.5 text-xs text-slate-600">
                  {span.kind}
                </span>
                <span className={cn("truncate", isError ? "text-red-700" : "text-slate-800")}>
                  {span.name}
                </span>
                {isError ? <span className="text-xs font-medium text-red-700">Error</span> : null}
              </button>
            </div>
            <div className="relative h-3 flex-1" aria-hidden="true">
              {bar.width === null ? null : (
                <span
                  className={cn(
                    "absolute inset-y-0 min-w-[2px] rounded-sm",
                    isError ? "bg-red-500" : "bg-indigo-500",
                  )}
                  style={{ left: `${bar.left}%`, width: `${bar.width}%` }}
                />
              )}
            </div>
            <span className="w-20 shrink-0 pr-2 text-right tabular-nums text-slate-600">
              {formatDuration(span.duration_ms)}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

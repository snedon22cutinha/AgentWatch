import type { Span } from "@/types/telemetry";

/**
 * Spans arrive in tree pre-order with `depth`. A span has children when the next one is deeper;
 * collapsing a span hides every following span that is deeper than it.
 */
export function visibleSpans(
  spans: Span[],
  collapsed: ReadonlySet<string>,
): { span: Span; hasChildren: boolean }[] {
  const out: { span: Span; hasChildren: boolean }[] = [];
  let hiddenBelow: number | null = null;
  spans.forEach((span, i) => {
    if (hiddenBelow !== null) {
      if (span.depth > hiddenBelow) return;
      hiddenBelow = null;
    }
    const hasChildren = (spans[i + 1]?.depth ?? -1) > span.depth;
    out.push({ span, hasChildren });
    if (hasChildren && collapsed.has(span.id)) hiddenBelow = span.depth;
  });
  return out;
}

/** Length of the waterfall's time axis: the trace duration, or later if a span ends after it. */
export function timelineLength(spans: Span[], traceDurationMs: number | null): number {
  return spans.reduce(
    (max, s) => Math.max(max, s.offset_ms + (s.duration_ms ?? 0)),
    traceDurationMs ?? 0,
  );
}

/** Bar position in percent. A span with no duration (unfinished) gets no width. */
export function barGeometry(span: Span, totalMs: number): { left: number; width: number | null } {
  if (totalMs <= 0) return { left: 0, width: span.duration_ms === null ? null : 100 };
  const left = Math.min(Math.max((span.offset_ms / totalMs) * 100, 0), 100);
  if (span.duration_ms === null) return { left, width: null };
  return { left, width: Math.min((span.duration_ms / totalMs) * 100, 100 - left) };
}

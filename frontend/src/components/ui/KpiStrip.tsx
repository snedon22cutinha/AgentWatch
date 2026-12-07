import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

/** Headline metrics as one ruled band. The 1px gaps show the background as dividers. */
export function KpiStrip({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <dl className={cn("grid gap-px border border-ink-200 bg-ink-200", className)}>{children}</dl>
  );
}

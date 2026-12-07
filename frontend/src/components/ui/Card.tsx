import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

export function Card({
  title,
  actions,
  className,
  children,
}: {
  title?: ReactNode;
  actions?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section className={cn("min-w-0 border-t border-ink-200", className)}>
      {title || actions ? (
        <header className="flex items-center justify-between gap-4 pt-3">
          {title ? <h2 className="text-sm font-semibold text-ink-800">{title}</h2> : <span />}
          {actions}
        </header>
      ) : null}
      <div className="py-3">{children}</div>
    </section>
  );
}

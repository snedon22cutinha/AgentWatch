import type { ReactNode } from "react";

import { Card } from "./Card";
import { EmptyState } from "./EmptyState";
import { ErrorState } from "./ErrorState";
import { LoadingState } from "./LoadingState";

/**
 * Frame for a chart with the mandatory loading / error / empty states. The chart itself is
 * rendered only when real data is present.
 */
export function ChartCard({
  title,
  isLoading,
  error,
  isEmpty,
  onRetry,
  height = 240,
  className,
  children,
}: {
  title: ReactNode;
  isLoading: boolean;
  error?: unknown;
  isEmpty: boolean;
  onRetry?: () => void;
  height?: number;
  className?: string;
  children: ReactNode;
}) {
  let body: ReactNode;
  if (isLoading) body = <LoadingState />;
  else if (error) body = <ErrorState title="Couldn't load chart" error={error} onRetry={onRetry} />;
  else if (isEmpty) body = <EmptyState />;
  else body = children;
  return (
    <Card title={title} className={className}>
      <div style={{ minHeight: height }} className="flex flex-col justify-center">
        {body}
      </div>
    </Card>
  );
}

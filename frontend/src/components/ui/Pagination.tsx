import { formatNumber } from "@/lib/format";

import { Button } from "./Button";

/** Offset pagination controls matching the backend `Page` envelope. */
export function Pagination({
  total,
  limit,
  offset,
  onOffsetChange,
}: {
  total: number;
  limit: number;
  offset: number;
  onOffsetChange: (offset: number) => void;
}) {
  if (total === 0) return null;
  const first = offset + 1;
  const last = Math.min(offset + limit, total);
  const hasPrev = offset > 0;
  const hasNext = offset + limit < total;
  return (
    <nav
      aria-label="Pagination"
      className="flex items-center justify-between border-t border-slate-100 px-3 py-2 text-sm text-slate-600"
    >
      <p>
        Showing <span className="font-medium">{formatNumber(first)}</span>–
        <span className="font-medium">{formatNumber(last)}</span> of{" "}
        <span className="font-medium">{formatNumber(total)}</span>
      </p>
      <div className="flex gap-2">
        <Button
          variant="secondary"
          size="sm"
          disabled={!hasPrev}
          onClick={() => onOffsetChange(Math.max(0, offset - limit))}
        >
          Previous
        </Button>
        <Button
          variant="secondary"
          size="sm"
          disabled={!hasNext}
          onClick={() => onOffsetChange(offset + limit)}
        >
          Next
        </Button>
      </div>
    </nav>
  );
}

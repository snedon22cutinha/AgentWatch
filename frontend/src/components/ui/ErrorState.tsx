import { getErrorMessage, isApiError } from "@/api/errors";

import { Button } from "./Button";

export function ErrorState({
  title = "Something went wrong",
  error,
  onRetry,
}: {
  title?: string;
  error: unknown;
  onRetry?: () => void;
}) {
  const requestId = isApiError(error) ? error.requestId : null;
  return (
    <div
      role="alert"
      className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center"
    >
      <p className="text-sm font-medium text-red-700">{title}</p>
      <p className="max-w-md text-sm text-slate-600">{getErrorMessage(error)}</p>
      {requestId ? <p className="text-xs text-slate-400">Request ID: {requestId}</p> : null}
      {onRetry ? (
        <Button variant="secondary" size="sm" className="mt-2" onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </div>
  );
}

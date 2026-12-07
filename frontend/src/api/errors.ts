import type { ApiErrorBody, ValidationErrorDetail } from "@/types/api";

/** Client-side error codes that the backend never sends. */
export type ClientErrorCode = "network_error" | "timeout" | "aborted" | "invalid_response";

/**
 * Every failed API call rejects with an ApiError, whatever went wrong: an error envelope from
 * the backend, a non-JSON error page from a proxy, a network failure or a timeout.
 */
export class ApiError extends Error {
  readonly status: number; // 0 when no HTTP response was received
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string | null;

  constructor(opts: {
    status: number;
    code: string;
    message: string;
    details?: unknown;
    requestId?: string | null;
  }) {
    super(opts.message);
    this.name = "ApiError";
    this.status = opts.status;
    this.code = opts.code;
    this.details = opts.details ?? null;
    this.requestId = opts.requestId ?? null;
  }

  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  get isNetworkError(): boolean {
    return this.status === 0;
  }

  /** Worth retrying: no response, a gateway/server error, or rate limiting. */
  get isRetryable(): boolean {
    if (this.status === 0) return this.code === "network_error" || this.code === "timeout";
    return this.status >= 500 || this.status === 429;
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError;
}

function isErrorBody(value: unknown): value is ApiErrorBody {
  if (typeof value !== "object" || value === null || !("error" in value)) return false;
  const inner = value.error;
  return (
    typeof inner === "object" &&
    inner !== null &&
    typeof (inner as { code?: unknown }).code === "string" &&
    typeof (inner as { message?: unknown }).message === "string"
  );
}

const STATUS_MESSAGES: Record<number, string> = {
  400: "The request was invalid.",
  401: "Your session has expired. Please sign in again.",
  403: "You don't have permission to do that.",
  404: "Not found.",
  409: "That conflicts with existing data.",
  413: "The request was too large.",
  422: "Some fields are invalid.",
  429: "Too many requests. Please wait a moment and try again.",
  500: "The server hit an unexpected error.",
  502: "The server is unreachable right now.",
  503: "The service is temporarily unavailable.",
  504: "The server took too long to respond.",
};

/** Build an ApiError from an HTTP response body (parsed JSON or raw text). */
export function errorFromResponse(
  status: number,
  body: unknown,
  requestId: string | null,
): ApiError {
  if (isErrorBody(body)) {
    return new ApiError({
      status,
      code: body.error.code,
      message: body.error.message,
      details: body.error.details,
      requestId,
    });
  }
  return new ApiError({
    status,
    code: "http_error",
    message: STATUS_MESSAGES[status] ?? `Request failed with status ${status}.`,
    details: typeof body === "string" && body.length > 0 ? body.slice(0, 500) : null,
    requestId,
  });
}

function isValidationDetail(value: unknown): value is ValidationErrorDetail {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as { field?: unknown }).field === "string" &&
    typeof (value as { message?: unknown }).message === "string"
  );
}

/**
 * Field → message map for a 422 validation error, keyed by the last path segment
 * (e.g. "email"). Returns {} for any other error.
 */
export function getFieldErrors(error: unknown): Record<string, string> {
  if (!isApiError(error) || error.code !== "validation_error" || !Array.isArray(error.details)) {
    return {};
  }
  const result: Record<string, string> = {};
  for (const detail of error.details as unknown[]) {
    if (!isValidationDetail(detail)) continue;
    const key = detail.field.split(".").pop() ?? detail.field;
    if (key && !(key in result)) result[key] = detail.message.replace(/^Value error, /, "");
  }
  return result;
}

/** A message that is safe and useful to show to the user for any thrown value. */
export function getErrorMessage(error: unknown): string {
  if (isApiError(error)) {
    if (error.code === "network_error") {
      return "Can't reach the AgentWatch server. Check your connection and that the API is running.";
    }
    if (error.code === "timeout") return "The request timed out. Please try again.";
    if (error.status >= 500)
      return STATUS_MESSAGES[error.status] ?? "The server hit an unexpected error.";
    return error.message;
  }
  return "Something went wrong.";
}

/**
 * Centralised HTTP client. All backend calls go through `apiRequest` (see CLAUDE.md:
 * "all HTTP calls go through src/api/").
 *
 * - Base URL from VITE_API_BASE_URL; paths are relative to /api/v1.
 * - Sends the bearer token for authenticated calls (the default).
 * - Normalises every failure to ApiError.
 * - On 401 for an authenticated call, clears the token and notifies the auth layer.
 */

import { env } from "@/lib/env";
import { tokenStorage } from "@/lib/tokenStorage";

import { ApiError, errorFromResponse } from "./errors";

export const API_PREFIX = "/api/v1";
export const DEFAULT_TIMEOUT_MS = 30_000;

type QueryValue = string | number | boolean | null | undefined;
export type QueryParams = Record<string, QueryValue | readonly QueryValue[]>;

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** Serialised as JSON. */
  body?: unknown;
  /** Repeated keys for arrays; null/undefined values are skipped. */
  query?: QueryParams;
  /** Attach the stored access token (default true). */
  auth?: boolean;
  signal?: AbortSignal;
  timeoutMs?: number;
  headers?: Record<string, string>;
}

let unauthorizedHandler: (() => void) | null = null;

/** Registered by the auth layer; called after a 401 on an authenticated request. */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

export function buildUrl(
  path: string,
  query?: QueryParams,
  baseUrl: string = env.apiBaseUrl,
): string {
  const cleanPath = path.startsWith("/") ? path : `/${path}`;
  const params = new URLSearchParams();
  if (query) {
    for (const [key, raw] of Object.entries(query)) {
      const values: readonly QueryValue[] = Array.isArray(raw) ? raw : [raw as QueryValue];
      for (const value of values) {
        if (value === undefined || value === null) continue;
        params.append(key, String(value));
      }
    }
  }
  const qs = params.toString();
  return `${baseUrl}${API_PREFIX}${cleanPath}${qs ? `?${qs}` : ""}`;
}

async function readBody(response: Response): Promise<unknown> {
  if (response.status === 204 || response.status === 205) return undefined;
  const text = await response.text();
  if (text === "") return undefined;
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("json")) {
    try {
      return JSON.parse(text) as unknown;
    } catch {
      return text;
    }
  }
  return text;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = "GET",
    body,
    query,
    auth = true,
    signal,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    headers: extraHeaders,
  } = options;

  const headers: Record<string, string> = { Accept: "application/json", ...extraHeaders };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (auth) {
    const token = tokenStorage.get();
    if (token) headers.Authorization = `Bearer ${token}`;
  }

  // Combine the caller's signal (e.g. TanStack Query cancellation) with our timeout.
  const controller = new AbortController();
  const state = { timedOut: false };
  const timer = setTimeout(() => {
    state.timedOut = true;
    controller.abort();
  }, timeoutMs);
  const onAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener("abort", onAbort, { once: true });
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
      credentials: "omit",
    });
  } catch (cause) {
    if (state.timedOut) {
      throw new ApiError({ status: 0, code: "timeout", message: "The request timed out." });
    }
    if (controller.signal.aborted) {
      throw new ApiError({ status: 0, code: "aborted", message: "The request was cancelled." });
    }
    throw new ApiError({
      status: 0,
      code: "network_error",
      message: "Network request failed.",
      details: cause instanceof Error ? cause.message : null,
    });
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
  }

  const requestId = response.headers.get("x-request-id");
  let parsed: unknown;
  try {
    parsed = await readBody(response);
  } catch {
    throw new ApiError({
      status: response.status,
      code: "invalid_response",
      message: "Could not read the server response.",
      requestId,
    });
  }

  if (!response.ok) {
    const error = errorFromResponse(response.status, parsed, requestId);
    if (response.status === 401 && auth) {
      tokenStorage.clear();
      unauthorizedHandler?.();
    }
    throw error;
  }

  return parsed as T;
}

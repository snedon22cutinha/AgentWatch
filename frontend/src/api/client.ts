/**
 * Centralised HTTP client. All backend calls go through `apiRequest` (see CLAUDE.md:
 * "all HTTP calls go through src/api/").
 *
 * - Base URL from VITE_API_BASE_URL; paths are relative to /api/v1.
 * - Sends the bearer token for authenticated calls (the default).
 * - Normalises every failure to ApiError.
 * - Refreshes an expired access token with the httpOnly refresh cookie, then retries once.
 * - Ends the session (and notifies the auth layer) when the refresh is refused.
 */

import { env } from "@/lib/env";
import { tokenStorage } from "@/lib/tokenStorage";
import type { TokenResponse } from "@/types/auth";

import { ApiError, errorFromResponse, isApiError } from "./errors";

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
  /** Send and accept the refresh cookie (sign-in endpoints only). */
  cookies?: boolean;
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

function endSession(): void {
  tokenStorage.clear();
  unauthorizedHandler?.();
}

const CONFLICT_RETRY_MS = 500;
let refreshing: Promise<boolean> | null = null;

async function requestRefresh(): Promise<boolean> {
  for (let attempt = 0; ; attempt += 1) {
    if (!tokenStorage.hasSession()) return false; // signed out while waiting
    try {
      const token = await send<TokenResponse>("/auth/refresh", {
        method: "POST",
        auth: false,
        cookies: true,
      });
      if (!tokenStorage.hasSession()) return false;
      tokenStorage.set(token.access_token, token.expires_in);
      return true;
    } catch (error) {
      if (!isApiError(error)) throw error;
      if (error.status === 401 || error.status === 403) return false;
      // Another tab rotated the cookie a moment ago; the browser now holds the new one.
      if (error.code !== "refresh_conflict" || attempt > 0) throw error;
      await new Promise((resolve) => setTimeout(resolve, CONFLICT_RETRY_MS));
    }
  }
}

/**
 * One refresh at a time, in this tab (shared promise) and across tabs (web lock). Resolves false
 * when the session is over; rejects when the server could not be reached.
 */
function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      // `navigator.locks` is missing outside secure contexts.
      const locks = (navigator as { locks?: LockManager }).locks;
      if (!locks) return await requestRefresh();
      return (await locks.request("agentwatch-refresh", requestRefresh)) as boolean;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  if (options.auth === false) return send<T>(path, options);

  const expired = tokenStorage.get() === null && tokenStorage.hasSession();
  if (expired && !(await refreshSession())) endSession();
  const used = tokenStorage.get();
  try {
    return await send<T>(path, options);
  } catch (error) {
    if (!isApiError(error) || error.status !== 401) throw error;
    // The token may have been replaced while this request was in flight.
    const replaced = tokenStorage.get() !== null && tokenStorage.get() !== used;
    if (!replaced && !(tokenStorage.hasSession() && (await refreshSession()))) {
      endSession();
      throw error;
    }
    try {
      return await send<T>(path, options);
    } catch (retryError) {
      if (isApiError(retryError) && retryError.status === 401) endSession();
      throw retryError;
    }
  }
}

async function send<T>(path: string, options: RequestOptions): Promise<T> {
  const {
    method = "GET",
    body,
    query,
    auth = true,
    cookies = false,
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
      credentials: cookies ? "include" : "omit",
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

  if (!response.ok) throw errorFromResponse(response.status, parsed, requestId);

  return parsed as T;
}

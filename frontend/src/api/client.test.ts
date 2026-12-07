import { afterEach, describe, expect, it, vi } from "vitest";

import { tokenStorage } from "@/lib/tokenStorage";
import { errorBody, mockFetch } from "@/test/fetchMock";

import { apiRequest, buildUrl, setUnauthorizedHandler } from "./client";
import { ApiError } from "./errors";

afterEach(() => {
  setUnauthorizedHandler(null);
  vi.useRealTimers();
});

describe("buildUrl", () => {
  it("joins base URL, /api/v1 prefix and path", () => {
    expect(buildUrl("/projects", undefined, "http://localhost:8000")).toBe(
      "http://localhost:8000/api/v1/projects",
    );
    expect(buildUrl("projects", undefined, "")).toBe("/api/v1/projects");
  });

  it("serialises query params, repeating arrays and skipping null/undefined", () => {
    const url = buildUrl(
      "/traces",
      { status: ["error", "running"], limit: 50, name: undefined, user: null, has_error: false },
      "http://x",
    );
    expect(url).toBe("http://x/api/v1/traces?status=error&status=running&limit=50&has_error=false");
  });

  it("uses VITE_API_BASE_URL by default", () => {
    expect(buildUrl("/auth/me")).toBe("http://api.test/api/v1/auth/me");
  });
});

describe("apiRequest", () => {
  it("returns parsed JSON and sends JSON bodies", async () => {
    const { calls } = mockFetch({ "POST /things": { status: 201, body: { id: "1" } } });
    await expect(apiRequest("/things", { method: "POST", body: { a: 1 } })).resolves.toEqual({
      id: "1",
    });
    expect(calls[0]!.headers["Content-Type"]).toBe("application/json");
    expect(calls[0]!.body).toEqual({ a: 1 });
  });

  it("returns undefined for 204 No Content", async () => {
    mockFetch({ "DELETE /things/1": { status: 204 } });
    await expect(apiRequest("/things/1", { method: "DELETE" })).resolves.toBeUndefined();
  });

  it("attaches the bearer token when signed in, and not when auth is false", async () => {
    tokenStorage.set("tok-123", 3600);
    const { calls } = mockFetch({ "GET /a": { body: {} }, "POST /b": { body: {} } });
    await apiRequest("/a");
    await apiRequest("/b", { method: "POST", auth: false });
    expect(calls[0]!.headers.Authorization).toBe("Bearer tok-123");
    expect(calls[1]!.headers.Authorization).toBeUndefined();
  });

  it("normalises the backend error envelope, including request id", async () => {
    mockFetch({
      "GET /projects/x": {
        status: 404,
        body: errorBody("not_found", "Project not found"),
        headers: { "x-request-id": "req-1" },
      },
    });
    const error = await apiRequest("/projects/x").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 404,
      code: "not_found",
      message: "Project not found",
      requestId: "req-1",
    });
  });

  it("normalises non-JSON error pages from proxies", async () => {
    mockFetch({ "GET /a": { status: 502, text: "<html>Bad gateway</html>" } });
    const error = (await apiRequest("/a").catch((e: unknown) => e)) as ApiError;
    expect(error.code).toBe("http_error");
    expect(error.status).toBe(502);
    expect(error.message).toBe("The server is unreachable right now.");
    expect(error.isRetryable).toBe(true);
  });

  it("maps fetch failures to network_error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const error = (await apiRequest("/a").catch((e: unknown) => e)) as ApiError;
    expect(error).toMatchObject({ status: 0, code: "network_error" });
    expect(error.isRetryable).toBe(true);
  });

  it("times out slow requests", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init: RequestInit) =>
          new Promise((_resolve, reject) => {
            init.signal?.addEventListener("abort", () =>
              reject(new DOMException("aborted", "AbortError")),
            );
          }),
      ),
    );
    const error = (await apiRequest("/slow", { timeoutMs: 10 }).catch(
      (e: unknown) => e,
    )) as ApiError;
    expect(error.code).toBe("timeout");
  });

  it("reports caller cancellation as aborted (not retryable)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init: RequestInit) =>
          new Promise((_resolve, reject) => {
            init.signal?.addEventListener("abort", () =>
              reject(new DOMException("aborted", "AbortError")),
            );
          }),
      ),
    );
    const controller = new AbortController();
    const pending = apiRequest("/a", { signal: controller.signal }).catch((e: unknown) => e);
    controller.abort();
    const error = (await pending) as ApiError;
    expect(error.code).toBe("aborted");
    expect(error.isRetryable).toBe(false);
  });

  it("clears the token and notifies on 401 for authenticated calls", async () => {
    tokenStorage.set("stale", 3600);
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    const refused = { status: 401, body: errorBody("authentication_failed", "Bad token") };
    mockFetch({ "GET /auth/me": refused, "POST /auth/refresh": refused });
    await expect(apiRequest("/auth/me")).rejects.toMatchObject({ status: 401 });
    expect(tokenStorage.get()).toBeNull();
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("does not log out on 401 from unauthenticated calls (e.g. wrong password)", async () => {
    tokenStorage.set("keep", 3600);
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    mockFetch({
      "POST /auth/login": { status: 401, body: errorBody("authentication_failed", "Nope") },
    });
    await expect(apiRequest("/auth/login", { method: "POST", auth: false })).rejects.toMatchObject({
      status: 401,
    });
    expect(tokenStorage.get()).toBe("keep");
    expect(onUnauthorized).not.toHaveBeenCalled();
  });
});

describe("session refresh", () => {
  const fresh = { access_token: "fresh", token_type: "bearer", expires_in: 900 };
  const unauthorized = { status: 401, body: errorBody("authentication_failed", "expired") };
  const onlyFresh = ({ init }: { init: RequestInit }) =>
    (init.headers as Record<string, string>).Authorization === "Bearer fresh"
      ? { body: { ok: true } }
      : unauthorized;
  const paths = (calls: { url: URL }[]) => calls.map((c) => c.url.pathname.slice(7));

  it("refreshes once after a 401 and retries, even for parallel requests", async () => {
    tokenStorage.set("stale", 3600);
    const { calls } = mockFetch({
      "GET /a": onlyFresh,
      "GET /b": onlyFresh,
      "POST /auth/refresh": { body: fresh },
    });
    await expect(Promise.all([apiRequest("/a"), apiRequest("/b")])).resolves.toHaveLength(2);
    expect(paths(calls).filter((p) => p === "/auth/refresh")).toHaveLength(1);
  });

  it("refreshes before sending when the access token has expired", async () => {
    tokenStorage.set("old", 1); // inside the expiry skew
    const { calls } = mockFetch({ "GET /a": onlyFresh, "POST /auth/refresh": { body: fresh } });
    await apiRequest("/a");
    expect(paths(calls)).toEqual(["/auth/refresh", "/a"]);
  });

  it("keeps the session when the server cannot refresh right now", async () => {
    tokenStorage.set("stale", 3600);
    mockFetch({
      "GET /a": onlyFresh,
      "POST /auth/refresh": { status: 503, body: errorBody("http_error", "down") },
    });
    await expect(apiRequest("/a")).rejects.toMatchObject({ status: 503 });
    expect(tokenStorage.hasSession()).toBe(true);
  });

  it("retries when another tab refreshed at the same moment", async () => {
    tokenStorage.set("stale", 3600);
    let first = true;
    mockFetch({
      "GET /a": onlyFresh,
      "POST /auth/refresh": () => {
        const conflict = first;
        first = false;
        return conflict
          ? { status: 409, body: errorBody("refresh_conflict", "just refreshed") }
          : { body: fresh };
      },
    });
    await expect(apiRequest("/a")).resolves.toEqual({ ok: true });
  });

  it("sends the cookie only to sign-in endpoints", async () => {
    tokenStorage.set("stale", 3600);
    const { fn } = mockFetch({ "GET /a": onlyFresh, "POST /auth/refresh": { body: fresh } });
    await apiRequest("/a");
    expect(fn.mock.calls.map(([, init]) => init?.credentials)).toEqual(["omit", "include", "omit"]);
  });
});

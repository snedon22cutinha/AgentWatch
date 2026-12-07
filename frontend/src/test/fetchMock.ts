import { vi } from "vitest";

export interface MockResponseInit {
  status?: number;
  body?: unknown;
  /** Raw text body (sent instead of JSON). */
  text?: string;
  headers?: Record<string, string>;
}

type Handler = (req: {
  url: URL;
  init: RequestInit;
}) => MockResponseInit | Promise<MockResponseInit>;

export interface RecordedCall {
  method: string;
  url: URL;
  headers: Record<string, string>;
  body: unknown;
}

export function jsonResponse({
  status = 200,
  body,
  text,
  headers = {},
}: MockResponseInit): Response {
  if (text !== undefined) {
    return new Response(text, { status, headers: { "content-type": "text/html", ...headers } });
  }
  if (body === undefined || status === 204) return new Response(null, { status, headers });
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });
}

/**
 * Stub global fetch with a route table keyed by "METHOD /path" (path relative to /api/v1).
 * Unmatched requests fail the test loudly with a 599.
 */
export function mockFetch(routes: Record<string, Handler | MockResponseInit>) {
  const calls: RecordedCall[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(
      typeof input === "string" ? input : input instanceof URL ? input.href : input.url,
    );
    const method = (init.method ?? "GET").toUpperCase();
    const path = url.pathname.replace(/^\/api\/v1/, "");
    calls.push({
      method,
      url,
      headers: (init.headers ?? {}) as Record<string, string>,
      body: typeof init.body === "string" ? (JSON.parse(init.body) as unknown) : undefined,
    });
    const route = routes[`${method} ${path}`];
    if (!route) {
      return jsonResponse({
        status: 599,
        body: { error: { code: "unmocked", message: `${method} ${path}` } },
      });
    }
    const result = typeof route === "function" ? await route({ url, init }) : route;
    return jsonResponse(result);
  });
  vi.stubGlobal("fetch", fn);
  return { fn, calls };
}

export const errorBody = (code: string, message: string, details: unknown = null) => ({
  error: { code, message, details },
});

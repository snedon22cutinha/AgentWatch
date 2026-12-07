import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { createMemoryRouter, RouterProvider, type RouteObject } from "react-router";

import { AuthProvider } from "@/auth/AuthProvider";
import { routes as appRoutes } from "@/routes";

export function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
  });
}

/** Render the real route tree (or custom routes) at `path` with all app providers. */
export function renderApp(
  path = "/",
  opts: { routes?: RouteObject[]; queryClient?: QueryClient; state?: unknown } = {},
) {
  const queryClient = opts.queryClient ?? createTestQueryClient();
  const router = createMemoryRouter(opts.routes ?? appRoutes, {
    initialEntries: [
      {
        pathname: path.split("?")[0],
        search: path.includes("?") ? `?${path.split("?")[1]}` : "",
        state: opts.state,
      },
    ],
  });
  const result = render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...result, router, queryClient };
}

/** Render a single element inside a router + query client (no auth provider). */
export function renderWithRouter(ui: ReactElement, path = "/") {
  return renderApp(path, { routes: [{ path: "*", element: ui }] });
}

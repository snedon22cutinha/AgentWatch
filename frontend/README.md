# AgentWatch dashboard

React 18 + TypeScript + Vite + Tailwind + React Router 7 + TanStack Query.

```bash
cp .env.example .env.local   # set VITE_API_BASE_URL (backend origin)
npm install
npm run dev                  # http://localhost:5173
```

| Script                            | What it does                               |
| --------------------------------- | ------------------------------------------ |
| `npm test`                        | Vitest + React Testing Library             |
| `npm run typecheck`               | `tsc -b` (strict)                          |
| `npm run lint`                    | ESLint, zero warnings allowed              |
| `npm run format` / `format:check` | Prettier                                   |
| `npm run build`                   | Type-check and production build to `dist/` |

## Pages

| Route                             | Shows                                                  | Backend                                                       |
| --------------------------------- | ------------------------------------------------------ | ------------------------------------------------------------- |
| `/`                               | KPIs and time series                                   | `analytics/summary`, `analytics/timeseries`                   |
| `/traces`                         | Filterable, cursor-paginated list                      | `projects/{id}/traces`                                        |
| `/traces/:traceId`                | Span tree and waterfall, span detail (`?span=`)        | `traces/{id}`                                                 |
| `/tools`                          | Tool and API calls, latency, failure rate              | `analytics/breakdown?by=tool`                                 |
| `/models`                         | Tokens and cost by model, unknown prices flagged       | `analytics/breakdown?by=model`, `analytics/timeseries?model=` |
| `/errors`, `/errors/:fingerprint` | Grouped errors, occurrences, link to the failing span  | `projects/{id}/errors`                                        |
| `/quality`                        | The four dimensions over time and by model, low scores | `analytics/quality`, `analytics/quality/low-scores`           |
| `/settings`                       | Projects, retention, viewers, API keys, model pricing  | `projects`, `members`, `api-keys`, `pricing`                  |

## Sessions

The access token is kept in memory only. A reload or an expired token is renewed with the httpOnly refresh cookie; `localStorage` holds just a "signed in" flag. The cookie is `SameSite=Strict`, so the dashboard and API must be on the same site (`localhost` on two ports is fine). The backend's `CORS_ORIGINS` must list the dashboard's exact origin.

Viewers of a shared project get a read-only Settings page without keys or members.

## Layout

- `src/api/`: the only place that talks to the backend. `client.ts` (`apiRequest`, `ApiError`), one module per resource, `queryKeys.ts`, `queryClient.ts`.
- `src/auth/`: `AuthProvider`, `useAuth`, route guards.
- `src/components/ui/`: reusable building blocks, each with loading, empty and error states.
- `src/components/layout/`: app shell (sidebar, project switcher, time range, user menu).
- `src/hooks/`: `useCurrentProject` (`?project=`), `useTimeRange` (`?range=`), `useProjects`.
- `src/lib/`: env, token storage, formatters, time ranges, safe redirects, span tree, trace filters, chart series.
- `src/pages/`, `src/components/{traces,settings}/`: the dashboard pages and their parts.
- `src/types/`: mirrors backend response schemas.

Rules (see the root `CLAUDE.md`): no hardcoded metrics; unknown values render as "—"/"unknown", never 0; every view handles loading, empty ("No data yet") and error states.

## Docker

```bash
docker build --build-arg VITE_API_BASE_URL=http://localhost:8000 -t agentwatch-frontend .
docker run -p 8080:80 agentwatch-frontend
```

The build argument also sets the API origin allowed by the Content-Security-Policy (`security-headers.conf`), so rebuild when the API moves.

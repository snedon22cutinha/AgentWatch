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

## Layout

- `src/api/`: the only place that talks to the backend. `client.ts` (`apiRequest`, `ApiError`), one module per resource, `queryKeys.ts`, `queryClient.ts`.
- `src/auth/`: `AuthProvider`, `useAuth`, route guards.
- `src/components/ui/`: reusable building blocks, each with loading, empty and error states.
- `src/components/layout/`: app shell (sidebar, project switcher, time range, user menu).
- `src/hooks/`: `useCurrentProject` (`?project=`), `useTimeRange` (`?range=`), `useProjects`.
- `src/lib/`: env, token storage, formatters, time ranges, safe redirects.
- `src/types/`: mirrors backend response schemas.

Rules (see the root `CLAUDE.md`): no hardcoded metrics; unknown values render as "—"/"unknown", never 0; every view handles loading, empty ("No data yet") and error states.

## Docker

```bash
docker build --build-arg VITE_API_BASE_URL=http://localhost:8000 -t agentwatch-frontend .
docker run -p 8080:80 agentwatch-frontend
```

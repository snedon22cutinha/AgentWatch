#!/usr/bin/env bash
# Build and start a throwaway Compose stack, run the end-to-end test, then remove the stack and
# its volume. It uses its own project name, ports and random secrets and never reads your .env.
#
#   e2e/run.sh                      PYTHON=... chooses the interpreter (needs the SDK and pytest)
set -euo pipefail

cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-sdk/.venv/bin/python}"

export API_PORT="${E2E_API_PORT:-18000}"
export DASHBOARD_PORT="${E2E_DASHBOARD_PORT:-18080}"
export BIND_ADDRESS=127.0.0.1
export ENVIRONMENT=development
export EVALUATION_ENABLED=false
export SECRET_KEY="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(48))')"
export POSTGRES_PASSWORD="$("$PYTHON" -c 'import secrets; print(secrets.token_hex(16))')"
export POSTGRES_USER=agentwatch POSTGRES_DB=agentwatch
export CORS_ORIGINS="http://localhost:${DASHBOARD_PORT}"
export VITE_API_BASE_URL="http://localhost:${API_PORT}"

# --env-file /dev/null: ignore the developer's .env
COMPOSE=(docker compose --project-name agentwatch-e2e --env-file /dev/null)

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    "${COMPOSE[@]}" logs --tail 50 || true
  fi
  "${COMPOSE[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
  exit "$status"
}
trap cleanup EXIT

"${COMPOSE[@]}" up --build --detach --wait --wait-timeout 180

E2E_API_URL="$VITE_API_BASE_URL" \
E2E_DASHBOARD_URL="http://localhost:${DASHBOARD_PORT}" \
E2E_COMPOSE="${COMPOSE[*]}" \
  "$PYTHON" -m pytest e2e -q -p no:cacheprovider

#!/usr/bin/env bash
set -euo pipefail

API_URL="${API_URL:-http://localhost:8000}"
MCP_URL="${MCP_URL:-http://localhost:8001}"
WEB_URL="${WEB_URL:-http://localhost:3000}"

printf 'api liveness:  '
curl -fsS "$API_URL/healthz"
printf '\napi readiness: '
curl -fsS "$API_URL/readyz"
printf '\nmcp liveness:  '
curl -fsS "$MCP_URL/healthz"
printf '\nweb liveness:  '
curl -fsS "$WEB_URL/healthz"
printf '\n'

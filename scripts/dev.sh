#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

for command in uv node npm; do
  if ! command -v "$command" >/dev/null 2>&1; then
    echo "missing required command: $command" >&2
    exit 1
  fi
done

if [ ! -d apps/web/node_modules ]; then
  echo "apps/web/node_modules is missing; run: npm --prefix apps/web install" >&2
  exit 1
fi

pids=()
cleanup() {
  for pid in "${pids[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

start() {
  "$@" &
  pids+=("$!")
}

echo "api    http://localhost:8000"
echo "mcp    http://localhost:8001"
echo "web    http://localhost:3000"
echo "docs   http://localhost:8000/docs"

start env SERVICE_NAME=odp-api AUTH_MODE=dev uv run uvicorn odp_api.main:app --reload --host 127.0.0.1 --port 8000
start env SERVICE_NAME=odp-worker uv run python -m odp_worker
start env SERVICE_NAME=odp-mcp uv run uvicorn odp_mcp.main:app --reload --host 127.0.0.1 --port 8001
start npm --prefix apps/web run dev

wait

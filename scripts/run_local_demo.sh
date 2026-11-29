#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
: "${COUNSELBOT_TOKEN_SECRET:?Set COUNSELBOT_TOKEN_SECRET to at least 32 bytes}"
if (( ${#COUNSELBOT_TOKEN_SECRET} < 32 )); then
  printf 'COUNSELBOT_TOKEN_SECRET must be at least 32 bytes\n' >&2
  exit 2
fi

export COUNSELBOT_MODE=local-demo
export COUNSELBOT_LOCAL_DEMO=true
export COUNSELBOT_API_ORIGIN=http://127.0.0.1:8000
export COUNSELBOT_DEMO_PASSWORD="${COUNSELBOT_DEMO_PASSWORD:-demo@123}"
export HF_HUB_OFFLINE=1
export NEXT_TELEMETRY_DISABLED=1

"$ROOT/.venv/bin/counselbot-api" &
api_pid=$!
(
  cd "$ROOT/frontend"
  npm start
) &
frontend_pid=$!

cleanup() {
  kill "$frontend_pid" "$api_pid" 2>/dev/null || true
  wait "$frontend_pid" "$api_pid" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

printf 'CounselBot local extractive demo: http://127.0.0.1:3000\n'
printf 'API (loopback only): http://127.0.0.1:8000\n'
wait -n "$api_pid" "$frontend_pid"

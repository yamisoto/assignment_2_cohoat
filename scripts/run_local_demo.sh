#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
: "${COUNSELBOT_TOKEN_SECRET:?Set COUNSELBOT_TOKEN_SECRET to at least 32 bytes}"
if (( ${#COUNSELBOT_TOKEN_SECRET} < 32 )); then
  printf 'COUNSELBOT_TOKEN_SECRET must be at least 32 bytes\n' >&2
  exit 2
fi

token_secret="$COUNSELBOT_TOKEN_SECRET"
demo_password="${COUNSELBOT_DEMO_PASSWORD:-demo@123}"
runtime_path="${PATH:-/usr/local/bin:/usr/bin:/bin}"
runtime_home="${HOME:?HOME is required}"
runtime_tmp="${TMPDIR:-/opt/data/cache/scratch}"
fastembed_cache="${FASTEMBED_CACHE_PATH:-$runtime_tmp/fastembed_cache}"
hf_home="${HF_HOME:-$runtime_home/.cache/huggingface}"
npm_cache="${NPM_CONFIG_CACHE:-$runtime_home/.npm}"

clear_exported_environment() {
  local name
  while IFS= read -r name; do
    unset "$name"
  done < <(compgen -e)
}

spawn_api() (
  clear_exported_environment
  export PATH="$runtime_path"
  export HOME="$runtime_home"
  export TMPDIR="$runtime_tmp"
  export PYTHONPATH="$ROOT/src"
  export FASTEMBED_CACHE_PATH="$fastembed_cache"
  export HF_HOME="$hf_home"
  export HF_HUB_OFFLINE=1
  export TRANSFORMERS_OFFLINE=1
  export COUNSELBOT_MODE=local-demo
  export COUNSELBOT_TOKEN_SECRET="$token_secret"
  exec setsid "$ROOT/.venv/bin/counselbot-api"
)

spawn_frontend() (
  clear_exported_environment
  export PATH="$runtime_path"
  export HOME="$runtime_home"
  export TMPDIR="$runtime_tmp"
  export NPM_CONFIG_CACHE="$npm_cache"
  export NEXT_TELEMETRY_DISABLED=1
  export COUNSELBOT_LOCAL_DEMO=true
  export COUNSELBOT_API_ORIGIN=http://127.0.0.1:8000
  export COUNSELBOT_DEMO_PASSWORD="$demo_password"
  cd "$ROOT/frontend"
  exec setsid npm start
)

spawn_api &
api_pid=$!
spawn_frontend &
frontend_pid=$!

cleanup() {
  trap - EXIT INT TERM
  kill -TERM -- "-$frontend_pid" "-$api_pid" 2>/dev/null || true
  kill -TERM "$frontend_pid" "$api_pid" 2>/dev/null || true
  wait "$frontend_pid" "$api_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

printf 'CounselBot local extractive demo: http://127.0.0.1:3000\n'
printf 'API (loopback only): http://127.0.0.1:8000\n'
wait -n "$api_pid" "$frontend_pid"

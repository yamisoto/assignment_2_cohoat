#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ "${COUNSELBOT_LAUNCH_SCRUBBED:-}" != "1" ]]; then
  : "${COUNSELBOT_TOKEN_SECRET:?Set COUNSELBOT_TOKEN_SECRET to at least 32 bytes}"
  : "${HOME:?HOME is required}"
  if (( ${#COUNSELBOT_TOKEN_SECRET} < 32 )); then
    printf 'COUNSELBOT_TOKEN_SECRET must be at least 32 bytes\n' >&2
    exit 2
  fi

  token_secret="$COUNSELBOT_TOKEN_SECRET"
  demo_password="${COUNSELBOT_DEMO_PASSWORD:-demo@123}"
  runtime_path="${PATH:-/usr/local/bin:/usr/bin:/bin}"
  runtime_home="$HOME"
  runtime_tmp="${TMPDIR:-/opt/data/cache/scratch}"
  fastembed_cache="${FASTEMBED_CACHE_PATH:-$runtime_tmp/fastembed_cache}"
  hf_home="${HF_HOME:-$runtime_home/.cache/huggingface}"
  npm_cache="${NPM_CONFIG_CACHE:-$runtime_home/.npm}"

  umask 077
  secret_dir="$(mktemp -d "$runtime_tmp/counselbot-launch.XXXXXX")"
  secret_handoff="$secret_dir/secrets"
  trap 'rm -f -- "$secret_handoff"; rmdir -- "$secret_dir" 2>/dev/null || true' EXIT
  printf '%s\0%s\0' "$token_secret" "$demo_password" >"$secret_handoff"
  chmod 0600 "$secret_handoff"
  exec 9<"$secret_handoff"
  rm -f -- "$secret_handoff"
  rmdir -- "$secret_dir"
  trap - EXIT

  exec env -i \
    PATH="$runtime_path" \
    HOME="$runtime_home" \
    TMPDIR="$runtime_tmp" \
    FASTEMBED_CACHE_PATH="$fastembed_cache" \
    HF_HOME="$hf_home" \
    NPM_CONFIG_CACHE="$npm_cache" \
    COUNSELBOT_LAUNCH_SCRUBBED=1 \
    bash "$ROOT/scripts/run_local_demo.sh"
fi

IFS= read -r -d '' token_secret <&9
IFS= read -r -d '' demo_password <&9
if IFS= read -r -n 1 _extra <&9; then
  printf 'Invalid secret handoff\n' >&2
  exit 2
fi
exec 9<&-
unset COUNSELBOT_LAUNCH_SCRUBBED

runtime_path="${PATH:?PATH is required}"
runtime_home="${HOME:?HOME is required}"
runtime_tmp="${TMPDIR:?TMPDIR is required}"
fastembed_cache="${FASTEMBED_CACHE_PATH:?FASTEMBED_CACHE_PATH is required}"
hf_home="${HF_HOME:?HF_HOME is required}"
npm_cache="${NPM_CONFIG_CACHE:?NPM_CONFIG_CACHE is required}"

setsid env -i \
  PATH="$runtime_path" \
  HOME="$runtime_home" \
  TMPDIR="$runtime_tmp" \
  PYTHONPATH="$ROOT/src" \
  FASTEMBED_CACHE_PATH="$fastembed_cache" \
  HF_HOME="$hf_home" \
  HF_HUB_OFFLINE=1 \
  TRANSFORMERS_OFFLINE=1 \
  COUNSELBOT_MODE=local-demo \
  COUNSELBOT_TOKEN_SECRET="$token_secret" \
  "$ROOT/.venv/bin/counselbot-api" &
api_pid=$!

setsid env -i \
  PATH="$runtime_path" \
  HOME="$runtime_home" \
  TMPDIR="$runtime_tmp" \
  NPM_CONFIG_CACHE="$npm_cache" \
  NEXT_TELEMETRY_DISABLED=1 \
  COUNSELBOT_LOCAL_DEMO=true \
  COUNSELBOT_API_ORIGIN=http://127.0.0.1:8000 \
  COUNSELBOT_DEMO_PASSWORD="$demo_password" \
  npm --prefix "$ROOT/frontend" start &
frontend_pid=$!

cleanup() {
  trap - EXIT INT TERM
  kill -TERM -- "-$frontend_pid" "-$api_pid" 2>/dev/null || true
  kill -TERM "$frontend_pid" "$api_pid" 2>/dev/null || true
  for _attempt in {1..50}; do
    if ! kill -0 "$frontend_pid" "$api_pid" 2>/dev/null; then
      break
    fi
    sleep 0.1
  done
  kill -KILL -- "-$frontend_pid" "-$api_pid" 2>/dev/null || true
  kill -KILL "$frontend_pid" "$api_pid" 2>/dev/null || true
  wait "$frontend_pid" "$api_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

printf 'CounselBot local extractive demo: http://127.0.0.1:3000\n'
printf 'API (loopback only): http://127.0.0.1:8000\n'
wait -n "$api_pid" "$frontend_pid"

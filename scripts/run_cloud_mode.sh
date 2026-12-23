#!/usr/bin/env bash

signal_status_found=0
inherited_ignored_signals=0
while IFS=$'\t' read -r status_name status_value; do
  if [[ "$status_name" == "SigIgn:" ]]; then
    signal_status_found=1
    inherited_ignored_signals=$((16#$status_value))
    break
  fi
done <"/proc/$$/status"
if (( ! signal_status_found )); then
  printf 'Cannot verify inherited signal dispositions; refusing startup\n' >&2
  exit 125
fi
if (( inherited_ignored_signals & ((1 << (2 - 1)) | (1 << (15 - 1))) )); then
  printf 'SIGINT/SIGTERM has an inherited ignored disposition; refusing startup\n' >&2
  exit 125
fi

set -euo pipefail
trap 'exit 130' INT
trap 'exit 143' TERM
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ "${COUNSELBOT_CLOUD_LAUNCH_SCRUBBED:-}" != "1" ]]; then
  : "${COUNSELBOT_TOKEN_SECRET:?COUNSELBOT_TOKEN_SECRET is required}"
  : "${COUNSELBOT_CLOUDFLARE_ACCOUNT_ID:?COUNSELBOT_CLOUDFLARE_ACCOUNT_ID is required}"
  : "${COUNSELBOT_CLOUDFLARE_API_TOKEN:?COUNSELBOT_CLOUDFLARE_API_TOKEN is required}"
  : "${HOME:?HOME is required}"
  if (( ${#COUNSELBOT_TOKEN_SECRET} < 32 )); then
    printf 'COUNSELBOT_TOKEN_SECRET must be at least 32 bytes\n' >&2
    exit 2
  fi
  token_secret="$COUNSELBOT_TOKEN_SECRET"
  demo_password="${COUNSELBOT_DEMO_PASSWORD:-demo@123}"
  account_id="$COUNSELBOT_CLOUDFLARE_ACCOUNT_ID"
  api_token="$COUNSELBOT_CLOUDFLARE_API_TOKEN"
  runtime_path="${PATH:-/usr/local/bin:/usr/bin:/bin}"
  runtime_home="$HOME"
  runtime_tmp="${TMPDIR:-/opt/data/cache/scratch}"
  fastembed_cache="${FASTEMBED_CACHE_PATH:-$runtime_tmp/fastembed_cache}"
  hf_home="${HF_HOME:-$runtime_home/.cache/huggingface}"
  npm_cache="${NPM_CONFIG_CACHE:-$runtime_home/.npm}"

  umask 077
  secret_dir="$(mktemp -d "$runtime_tmp/counselbot-cloud-launch.XXXXXX")"
  secret_handoff="$secret_dir/secrets"
  trap 'rm -f -- "$secret_handoff"; rmdir -- "$secret_dir" 2>/dev/null || true' EXIT
  printf '%s\0%s\0%s\0%s\0' "$token_secret" "$demo_password" "$account_id" "$api_token" >"$secret_handoff"
  chmod 0600 "$secret_handoff"
  exec 9<"$secret_handoff"
  rm -f -- "$secret_handoff"
  rmdir -- "$secret_dir"
  trap - EXIT

  exec env -i \
    PATH="$runtime_path" HOME="$runtime_home" TMPDIR="$runtime_tmp" \
    FASTEMBED_CACHE_PATH="$fastembed_cache" HF_HOME="$hf_home" \
    NPM_CONFIG_CACHE="$npm_cache" COUNSELBOT_CLOUD_LAUNCH_SCRUBBED=1 \
    bash "$ROOT/scripts/run_cloud_mode.sh"
fi

exec env --default-signal=INT --default-signal=TERM --block-signal=INT --block-signal=TERM \
  "$ROOT/.venv/bin/python" -m counselbot.cloud_supervisor

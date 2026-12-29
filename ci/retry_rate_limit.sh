#!/usr/bin/env bash
# Runs a command, and tries again only if a registry said it was rate-limited (HTTP 429). GitHub's runners share IP
# addresses, so public.ecr.aws can refuse a pull because of someone else's traffic. Any other failure is final.
#   ci/retry_rate_limit.sh docker build .
set -uo pipefail

waits=(${RETRY_WAITS:-20 60 120})
log=$(mktemp)
trap 'rm -f "$log"' EXIT

for wait in "${waits[@]}" last; do
  "$@" 2>&1 | tee "$log"
  status=${PIPESTATUS[0]}
  [[ $status -eq 0 ]] && exit 0
  if [[ $wait == last ]] || ! grep -qiE '429 Too Many Requests|toomanyrequests' "$log"; then
    exit "$status"
  fi
  echo "Rate-limited by the registry. Trying again in ${wait}s."
  sleep "$wait"
done

#!/usr/bin/env bash
# infra/scripts/wait_healthy.sh - wait until an app answers on /health
#
# Usage:   bash infra/scripts/wait_healthy.sh <base-url> [timeout_seconds=300]
# Example: bash infra/scripts/wait_healthy.sh https://my-app.example.com 300
#
# Polls <base-url>/health every 10 seconds. Exit 0 as soon as it returns
# HTTP 200, exit 1 if that does not happen within the timeout. The default of
# 300 s covers a cold start of a container app that was scaled to zero.

set -euo pipefail

url="${1:-}"
timeout="${2:-300}"
if [ -z "$url" ]; then
  echo "Usage: $0 <base-url> [timeout_seconds]" >&2
  exit 2
fi

# Remove a trailing slash so we never build "//health".
url="${url%/}"
interval=10
# SECONDS is a bash variable counting wall-clock seconds since the script
# started, so time spent inside curl (--max-time) counts towards the timeout.

while true; do
  # -o /dev/null: discard the body; -w '%{http_code}': print only the status.
  # --max-time 10: a single request must not hang. -sS 2>/dev/null: no output
  # at all on errors (we print our own status line). "|| true": a failed
  # connection must not stop the script (set -e); the code is then "000".
  code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "${url}/health" 2>/dev/null || true)"
  if [ "$code" = "200" ]; then
    echo "${url}/health is healthy"
    exit 0
  fi
  if [ "$SECONDS" -ge "$timeout" ]; then
    echo "ERROR: ${url}/health not healthy after ${timeout}s (last status: ${code})" >&2
    exit 1
  fi
  echo "Waiting for ${url}/health (status: ${code}, ${SECONDS}s of ${timeout}s)"
  sleep "$interval"
done

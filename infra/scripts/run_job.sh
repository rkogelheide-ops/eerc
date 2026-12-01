#!/usr/bin/env bash
# run_job.sh - start one execution of the pipeline job and wait for its end
#
# Usage:
#   bash infra/scripts/run_job.sh <resource_group> <job> <image> <args...>
# Example:
#   bash infra/scripts/run_job.sh rg-eerc-staging eerc-job-staging \
#     myregistry.azurecr.io/catalogue:<sha> import dnb 2026-11-30 --complete
#
# The job container runs "python -m catalogue.jobs <args...>" (infra/environment/jobs.tf).
# Exit code 0 when the execution succeeded; 1 when it failed, was stopped,
# or did not end within JOB_TIMEOUT seconds (default 20700 = 5 h 45 min, just
# under the 6-hour limit of a GitHub-hosted job).
#
# Signing in again while waiting: the az sign-in of azure/login cannot be
# refreshed after about 10 minutes, so the script signs in again every
# 8 minutes with az_relogin.sh (does nothing outside GitHub Actions).

set -euo pipefail

if [ $# -lt 4 ]; then
  echo "Usage: $0 <resource_group> <job> <image> <args...>" >&2
  exit 2
fi
rg="$1"
job="$2"
image="$3"
shift 3

timeout="${JOB_TIMEOUT:-20700}"
interval=15
relogin_every=480
last_login=$SECONDS
here="$(dirname "$0")"

relogin() {
  bash "$here/az_relogin.sh"
  last_login=$SECONDS
}

relogin
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
# All arguments as ONE value: az would read "--complete" as its own option.
# catalogue.jobs splits the string again.
execution="$(az containerapp job start --name "$job" --resource-group "$rg" \
  --image "$image" --args "$*" --query name --output tsv)"
echo "Execution ${execution} of ${job} started at ${started_at}: $*"
if [ -n "${GITHUB_OUTPUT:-}" ]; then
  echo "execution=${execution}" >> "$GITHUB_OUTPUT"
fi

while true; do
  if [ $((SECONDS - last_login)) -ge "$relogin_every" ]; then
    relogin
  fi
  status="$(az containerapp job execution show --name "$job" --resource-group "$rg" \
    --job-execution-name "$execution" --query properties.status --output tsv)"
  case "$status" in
    Succeeded)
      echo "Execution ${execution} succeeded after ${SECONDS}s"
      exit 0
      ;;
    Failed|Stopped|Degraded)
      echo "ERROR: execution ${execution} ended with status ${status}; see the job logs in Log Analytics" >&2
      exit 1
      ;;
  esac
  if [ "$SECONDS" -ge "$timeout" ]; then
    echo "ERROR: execution ${execution} still ${status} after ${timeout}s; it keeps running in Azure (job timeout 6 h)" >&2
    exit 1
  fi
  echo "Execution ${execution}: ${status} (${SECONDS}s)"
  sleep "$interval"
done

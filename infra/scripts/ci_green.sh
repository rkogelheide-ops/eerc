#!/usr/bin/env bash
# infra/scripts/ci_green.sh - check that CI passed for a commit
#
# Usage:   bash infra/scripts/ci_green.sh <full-commit-sha>
# Needs:   gh CLI with GH_TOKEN set (in workflows) or logged in (locally).
#
# Finds the newest run of the "ci.yml" workflow for that commit. If it is
# still running, waits for it. Exit 0 only if the conclusion is "success";
# otherwise prints the reason and exits 1. Used as a gate before deploying.

set -euo pipefail

sha="${1:-}"
if [ -z "$sha" ]; then
  echo "Usage: $0 <commit-sha>" >&2
  exit 2
fi

# Helper: print one field of the newest ci.yml run for this commit.
# --limit 1 returns the newest run; --jq picks the field from the list.
# "// empty" prints nothing if there is no run or the field is null.
latest_run_field() {
  gh run list --workflow ci.yml --commit "$sha" --limit 1 \
    --json databaseId,status,conclusion \
    --jq ".[0].$1 // empty"
}

run_id="$(latest_run_field databaseId)"
if [ -z "$run_id" ]; then
  echo "No CI run for ${sha}"
  exit 1
fi

status="$(latest_run_field status)"
if [ "$status" != "completed" ]; then
  echo "CI run ${run_id} is ${status}, waiting for it to finish"
  # "gh run watch" blocks until the run is done. Its own exit code is ignored
  # because we read the final conclusion again below.
  gh run watch "$run_id" > /dev/null || true
fi

# Re-read the result (it may have changed while we waited).
conclusion="$(latest_run_field conclusion)"
if [ "$conclusion" = "success" ]; then
  echo "CI is green for ${sha}"
  exit 0
fi
echo "CI not green for ${sha}: ${conclusion:-unknown}"
exit 1

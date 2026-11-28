#!/usr/bin/env bash
# infra/scripts/ci_green.sh - check that the CI tests passed for a commit
#
# Usage:   bash infra/scripts/ci_green.sh <full-commit-sha>
# Needs:   gh CLI with GH_TOKEN set (in workflows) or logged in (locally).
#
# Finds the newest run of the "ci.yml" workflow for that commit and looks
# only at its job named "test" (the test suite). The other job of that run,
# "deploy-staging", is ignored: a failed staging deploy does not make the
# code untested. If the test job is still queued or running, waits for it.
# Exit 0 only if the test job's conclusion is "success"; otherwise prints
# the reason and exits 1. Used as a gate before deploying.

set -euo pipefail

sha="${1:-}"
if [ -z "$sha" ]; then
  echo "Usage: $0 <commit-sha>" >&2
  exit 2
fi

# Seconds between two checks while the test job is still running.
interval=20

# The newest ci.yml run for this commit. --limit 1 returns the newest run;
# "// empty" prints nothing if there is no run.
run_id="$(gh run list --workflow ci.yml --commit "$sha" --limit 1 \
  --json databaseId --jq '.[0].databaseId // empty')"
if [ -z "$run_id" ]; then
  echo "No CI run for ${sha}"
  exit 1
fi

# Helper: print one field (status or conclusion) of the job "test" in that
# run. select(...) keeps only the job with that name.
test_job_field() {
  gh run view "$run_id" --json jobs \
    --jq ".jobs[] | select(.name == \"test\") | .$1 // empty"
}

# Wait while the test job has not finished (queued, in_progress, ...).
# A job that does not exist yet (run just created) also counts as waiting.
while true; do
  status="$(test_job_field status)"
  if [ "$status" = "completed" ]; then
    break
  fi
  # No test job, but the whole run is over (e.g. cancelled before the job
  # started): it will never appear, so stop waiting.
  if [ -z "$status" ] && \
     [ "$(gh run view "$run_id" --json status --jq .status)" = "completed" ]; then
    echo "CI tests not green for ${sha}: run ${run_id} has no test job"
    exit 1
  fi
  echo "CI run ${run_id}: job test is ${status:-not started}, waiting"
  sleep "$interval"
done

conclusion="$(test_job_field conclusion)"
if [ "$conclusion" = "success" ]; then
  echo "CI tests are green for ${sha}"
  exit 0
fi
echo "CI tests not green for ${sha}: ${conclusion:-unknown}"
exit 1

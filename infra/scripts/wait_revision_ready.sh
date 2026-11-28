#!/usr/bin/env bash
# infra/scripts/wait_revision_ready.sh - wait until a container app RUNS a given image
#
# Usage:   bash infra/scripts/wait_revision_ready.sh <app> <image> [timeout_seconds=300]
# Example: bash infra/scripts/wait_revision_ready.sh favorites-staging \
#            myregistry.azurecr.io/favorites:<sha> 300
# Needs:   az CLI logged in (azure/login) and the environment variable
#          RESOURCE_GROUP (resource group of the app).
#
# Why: "az containerapp update --image ..." creates a new REVISION (a new
# version of the app). Our apps use revision mode "Single": traffic moves
# to the new revision only once its readiness probe (GET /health) succeeds.
# If the new revision never gets ready, Azure keeps serving the OLD one, so
# a plain check of the URL would still say "healthy". This script checks
# that the newest revision is also the newest READY revision, and that this
# ready revision runs exactly <image>.
#
# Polls every 10 seconds. Exit 0 when that is true, exit 1 when the newest
# revision reports a failure or the timeout (wall clock) is reached.
# A ready revision with ANOTHER image is not an error right away: just after
# "az containerapp update" Azure may not have registered the new revision
# yet, so the old one still looks like "newest and ready". The script keeps
# waiting; if the expected image never shows up, the timeout ends it. Each
# waiting line prints the states and the image of the newest revision, which
# helps to see what is going on.

set -euo pipefail

: "${RESOURCE_GROUP:?RESOURCE_GROUP is not set}"

app="${1:-}"
image="${2:-}"
timeout="${3:-300}"
if [ -z "$app" ] || [ -z "$image" ]; then
  echo "Usage: $0 <app> <image> [timeout_seconds]" >&2
  exit 2
fi

interval=10
# SECONDS counts wall-clock seconds since the script started (bash built-in),
# so the time the az calls take counts towards the timeout.

# Helper: print one property of the app, e.g. app_field latestRevisionName.
# --output tsv prints the plain value (nothing for null).
app_field() {
  az containerapp show --name "$app" --resource-group "$RESOURCE_GROUP" \
    --query "properties.$1" --output tsv
}

# Helper: print one property of a revision: revision_field <revision> <path>.
revision_field() {
  az containerapp revision show --name "$app" --resource-group "$RESOURCE_GROUP" \
    --revision "$1" --query "properties.$2" --output tsv
}

while true; do
  # Each az call is assigned to a variable on its own line, so a failing
  # call (expired login, network) stops the script under "set -e".
  latest="$(app_field latestRevisionName)"
  ready="$(app_field latestReadyRevisionName)"

  # Empty until the newest revision is known (printed as "?" below).
  provisioning=""
  running=""
  latest_image=""
  if [ -n "$latest" ]; then
    # State of the newest revision: provisioningState is "Provisioning",
    # "Provisioned" or "Failed"; runningState is e.g. "Activating",
    # "Running", "Processing" or "Failed". Only "Failed" stops us early;
    # everything else may still turn into ready.
    provisioning="$(revision_field "$latest" provisioningState)"
    running="$(revision_field "$latest" runningState)"
    if [ "$provisioning" = "Failed" ] || [ "$running" = "Failed" ]; then
      echo "ERROR: revision ${latest} of ${app} failed (provisioning: ${provisioning}, running: ${running})" >&2
      exit 1
    fi
    # The image the newest revision runs (first and only container).
    latest_image="$(revision_field "$latest" "template.containers[0].image")"
  fi

  # Done when the newest revision is also the newest READY one and runs
  # the image we expect. If it is ready but runs another image, the update
  # may not have registered yet (or another deployment happened): keep
  # waiting until the timeout.
  if [ -n "$latest" ] && [ "$latest" = "$ready" ] && [ "$latest_image" = "$image" ]; then
    echo "Revision ${ready} of ${app} is ready and runs ${image}"
    exit 0
  fi

  # One line with everything observed in this round, for the log.
  status="newest: ${latest:-?}, ready: ${ready:-none}, provisioning: ${provisioning:-?}, running: ${running:-?}, image: ${latest_image:-?}"
  if [ "$SECONDS" -ge "$timeout" ]; then
    echo "ERROR: ${app} does not run ${image} on a ready newest revision after ${timeout}s (${status})" >&2
    exit 1
  fi
  echo "Waiting for ${app} to run ${image} (${status}, ${SECONDS}s of ${timeout}s)"
  sleep "$interval"
done

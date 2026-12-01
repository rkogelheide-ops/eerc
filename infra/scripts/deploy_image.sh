#!/usr/bin/env bash
# deploy_image.sh - migrate the database with a new image, then switch the website to it
#
# Usage:
#   bash infra/scripts/deploy_image.sh <environment> <image>
# Example:
#   bash infra/scripts/deploy_image.sh staging myregistry.azurecr.io/catalogue:<sha>
#
# Steps, each one only after the previous succeeded:
#   1. run the job with "migrate" on the new image (a failing migration stops
#      the deploy before the website changes)
#   2. switch the website (eerc-web-<environment>) to the new image
#   3. wait until the newest revision is ready and runs that image
#   4. wait until <web_url>/health answers 200
# Names follow infra/environment: rg-eerc-<env>, eerc-web-<env>, eerc-job-<env>.

set -euo pipefail

if [ $# -ne 2 ]; then
  echo "Usage: $0 <environment> <image>" >&2
  exit 2
fi
env="$1"
image="$2"
rg="rg-eerc-${env}"
web="eerc-web-${env}"
job="eerc-job-${env}"
here="$(dirname "$0")"

bash "$here/run_job.sh" "$rg" "$job" "$image" migrate

# The wait below takes up to 10 minutes: start it with a fresh sign-in.
bash "$here/az_relogin.sh"
az containerapp update --name "$web" --resource-group "$rg" --image "$image" --output none

fqdn="$(az containerapp show --name "$web" --resource-group "$rg" \
  --query properties.configuration.ingress.fqdn --output tsv)"
RESOURCE_GROUP="$rg" bash "$here/wait_revision_ready.sh" "$web" "$image" 300
bash "$here/wait_healthy.sh" "https://${fqdn}" 300

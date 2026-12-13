#!/usr/bin/env bash
# deploy.sh - bring an environment to one image: infrastructure, schema, website, checks
#
# Usage:
#   bash infra/scripts/deploy.sh <environment> <image> [--allow-empty]
# Example:
#   bash infra/scripts/deploy.sh staging myregistry.azurecr.io/catalogue:<sha>
#
# Steps, each one only after the previous succeeded (issue #112):
#   1. terraform apply: settings, secrets and resources as in infra/environment
#      (the first run creates the environment). Image changes happen outside
#      Terraform (step 3), so the apply never swaps the website.
#   2. run the job with "migrate" on the new image (a failing migration stops
#      the deploy before the website changes)
#   3. switch the website (eerc-web-<environment>) to the new image and wait
#      until the newest revision is ready and runs it
#   4. <web_url>/health answers 200
#   5. <web_url>/health/smoke answers "ok": settings, read-only role, a search
#      and a person page on real data (infra/scripts/smoke.py). --allow-empty
#      also accepts an empty catalogue (a new environment before its import).
#
# Environment variables, set by the calling workflow:
#   ARM_USE_OIDC, ARM_CLIENT_ID, ARM_TENANT_ID, ARM_SUBSCRIPTION_ID  Terraform's sign-in
#   TFSTATE_STORAGE_ACCOUNT  storage account of the Terraform state
#   TF_VAR_*                 the remaining Terraform variables (acr_id, ...)
# Names follow infra/environment: rg-eerc-<env>, eerc-web-<env>, eerc-job-<env>.

set -euo pipefail

if [ $# -lt 2 ] || [ $# -gt 3 ]; then
  echo "Usage: $0 <environment> <image> [--allow-empty]" >&2
  exit 2
fi
env="$1"
image="$2"
smoke_flags=()
if [ "${3:-}" = "--allow-empty" ]; then
  smoke_flags=(--allow-empty)
elif [ -n "${3:-}" ]; then
  echo "Unknown option: $3" >&2
  exit 2
fi
: "${TFSTATE_STORAGE_ACCOUNT:?TFSTATE_STORAGE_ACCOUNT must be set}"

rg="rg-eerc-${env}"
web="eerc-web-${env}"
job="eerc-job-${env}"
here="$(dirname "$0")"
tf="${here}/../environment"

terraform -chdir="$tf" init -input=false \
  -backend-config="storage_account_name=${TFSTATE_STORAGE_ACCOUNT}" \
  -backend-config="key=environment-${env}.tfstate"
terraform -chdir="$tf" apply -input=false -auto-approve \
  -var "environment=${env}" -var "app_image=${image}"

bash "$here/az_relogin.sh"
bash "$here/run_job.sh" "$rg" "$job" "$image" migrate

bash "$here/az_relogin.sh"
az containerapp update --name "$web" --resource-group "$rg" --image "$image" --output none
fqdn="$(az containerapp show --name "$web" --resource-group "$rg" \
  --query properties.configuration.ingress.fqdn --output tsv)"
RESOURCE_GROUP="$rg" bash "$here/wait_revision_ready.sh" "$web" "$image" 300
bash "$here/wait_healthy.sh" "https://${fqdn}" 300
python3 "$here/smoke.py" "https://${fqdn}" "${smoke_flags[@]}"

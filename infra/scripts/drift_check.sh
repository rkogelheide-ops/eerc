#!/usr/bin/env bash
# drift_check.sh - does Azure still match infra/environment? (terraform plan, changes nothing)
#
# Usage:
#   bash infra/scripts/drift_check.sh <environment>
#
# Plans with the image the website runs now, so the image never shows up as a
# change. Exit 0: no drift. Exit 1: drift (the planned changes go to the run's
# summary) or an error. Runs from the workflow drift-check.yml (issue #112) with
# the same environment variables as deploy.sh (ARM_*, TFSTATE_STORAGE_ACCOUNT,
# TF_VAR_*).

set -euo pipefail

if [ $# -ne 1 ]; then
  echo "Usage: $0 <environment>" >&2
  exit 2
fi
env="$1"
: "${TFSTATE_STORAGE_ACCOUNT:?TFSTATE_STORAGE_ACCOUNT must be set}"
here="$(dirname "$0")"
tf="${here}/../environment"
summary="${GITHUB_STEP_SUMMARY:-/dev/null}"

# The state check before may have waited for minutes; the sign-in lasts ~10 min.
bash "$here/az_relogin.sh"
image="$(az containerapp show --name "eerc-web-${env}" --resource-group "rg-eerc-${env}" \
  --query "properties.template.containers[0].image" --output tsv)"

terraform -chdir="$tf" init -input=false \
  -backend-config="storage_account_name=${TFSTATE_STORAGE_ACCOUNT}" \
  -backend-config="key=environment-${env}.tfstate"

set +e
terraform -chdir="$tf" plan -input=false -no-color -lock-timeout=5m -detailed-exitcode -var "environment=${env}" -var "app_image=${image}" | tee plan.txt
status=${PIPESTATUS[0]}
set -e

case "$status" in
  0)
    echo "No drift: ${env} matches infra/environment"
    echo "### ${env}: no drift" >> "$summary"
    ;;
  2)
    echo "ERROR: ${env} has drifted from infra/environment" >&2
    {
      echo "### ${env}: drift"
      echo ""
      echo "Terraform would change (see the log for details):"
      echo ""
      echo '```'
      grep -E '^\s*# .* (will be|must be)' plan.txt || true
      grep -E '^Plan: ' plan.txt || true
      echo '```'
    } >> "$summary"
    exit 1
    ;;
  *)
    echo "ERROR: terraform plan failed (exit ${status})" >&2
    exit 1
    ;;
esac

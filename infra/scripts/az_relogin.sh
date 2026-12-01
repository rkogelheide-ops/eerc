#!/usr/bin/env bash
# az_relogin.sh - sign the Azure CLI in again with a fresh GitHub OIDC token
#
# Usage: bash infra/scripts/az_relogin.sh
#
# azure/login signs in with a GitHub OIDC token that Azure only accepts for
# about 10 minutes; after that the az CLI can no longer refresh its access.
# Long steps (imports, deploys) call this script to sign in again. It asks
# GitHub for a new token (possible in any job with "id-token: write") and
# needs AZURE_CLIENT_ID, AZURE_TENANT_ID and AZURE_SUBSCRIPTION_ID.
# Outside GitHub Actions it does nothing, so the scripts also run on a laptop
# after "az login".

set -euo pipefail

if [ -z "${ACTIONS_ID_TOKEN_REQUEST_URL:-}" ]; then
  exit 0
fi

# GitHub's token service answers 503 now and then (seen on staging,
# 2026-12-01): retry for about a minute before giving up.
token="$(curl -sS --fail --retry 6 --retry-delay 10 --retry-all-errors \
  -H "Authorization: bearer ${ACTIONS_ID_TOKEN_REQUEST_TOKEN}" \
  "${ACTIONS_ID_TOKEN_REQUEST_URL}&audience=api://AzureADTokenExchange" | jq -r .value)"
az login --service-principal --username "$AZURE_CLIENT_ID" --tenant "$AZURE_TENANT_ID" \
  --federated-token "$token" --output none
az account set --subscription "$AZURE_SUBSCRIPTION_ID"

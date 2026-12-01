#!/usr/bin/env bash
# staging_state.sh - is an environment there, and does its database run?
#
# Usage:
#   bash infra/scripts/staging_state.sh <environment> [--wait]
# Prints exactly one word:
#   missing  - the resource group rg-eerc-<environment> does not exist
#   <state>  - the PostgreSQL server's state: Ready, Stopped, Starting,
#              Stopping, Updating, ...
# --wait: while the server is changing (Starting, Stopping, Updating,
# Restarting), wait up to 15 minutes until it is Ready or Stopped.
# With GITHUB_OUTPUT set, it also writes state=<word> and, when the group
# exists, server=<name of the PostgreSQL server> as step outputs.

set -euo pipefail

if [ $# -lt 1 ] || [ $# -gt 2 ]; then
  echo "Usage: $0 <environment> [--wait]" >&2
  exit 2
fi
rg="rg-eerc-$1"
wait="${2:-}"

exists="$(az group exists --name "$rg")"
if [ "$exists" != "true" ]; then
  state="missing"
  server=""
else
  server="$(az postgres flexible-server list --resource-group "$rg" --query "[0].name" --output tsv)"
  if [ -z "$server" ]; then
    state="missing"
  else
    while true; do
      state="$(az postgres flexible-server show --resource-group "$rg" --name "$server" \
        --query state --output tsv)"
      case "$state" in
        Starting|Stopping|Updating|Restarting) ;;
        *) break ;;
      esac
      if [ "$wait" != "--wait" ] || [ "$SECONDS" -ge 900 ]; then
        break
      fi
      echo "Server ${server} is ${state}, waiting" >&2
      sleep 20
    done
  fi
fi

echo "$state"
if [ -n "${GITHUB_OUTPUT:-}" ]; then
  {
    echo "state=${state}"
    echo "server=${server}"
  } >> "$GITHUB_OUTPUT"
fi

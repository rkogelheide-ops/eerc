#!/usr/bin/env bash
# infra/scripts/db_firewall.sh - open or close the database firewall for this runner
#
# Why: the PostgreSQL server only accepts connections from allowed IP addresses.
# A GitHub runner has a new public IP on every run, so before it may dump or
# restore a database we add a firewall rule for its IP, and remove it afterwards.
#
# Usage:   bash infra/scripts/db_firewall.sh open|close
# Needs:   az CLI logged in (azure/login) and the environment variables
#          RESOURCE_GROUP (resource group of the server) and PG_SERVER (server name).
# Rule:    always named "github-runner", so "open" can replace it and
#          "close" knows what to remove.

# -e: stop at the first failing command; -u: unset variable is an error;
# -o pipefail: a failure inside a pipe counts as failure of the whole pipe.
set -euo pipefail

RULE_NAME="github-runner"

# ${VAR:?message} aborts with "message" if VAR is unset or empty.
: "${RESOURCE_GROUP:?RESOURCE_GROUP is not set}"
: "${PG_SERVER:?PG_SERVER is not set}"

action="${1:-}"

case "$action" in
  open)
    # Ask an external service for the public IP address this runner uses.
    # -f: fail on HTTP errors, -sS: silent but still show errors,
    # --max-time: do not hang, --retry 2: try again on transient errors.
    ip="$(curl -fsS --max-time 15 --retry 2 https://api.ipify.org)"
    if [ -z "$ip" ]; then
      echo "ERROR: could not determine the runner's public IP address" >&2
      exit 1
    fi
    echo "Opening database firewall for ${ip}"
    # "create" on an existing rule name updates it, so this is idempotent.
    # A single IP is a range whose start and end address are the same.
    az postgres flexible-server firewall-rule create \
      --resource-group "$RESOURCE_GROUP" \
      --server-name "$PG_SERVER" \
      --name "$RULE_NAME" \
      --start-ip-address "$ip" \
      --end-ip-address "$ip" \
      --output none
    ;;
  close)
    echo "Closing database firewall rule ${RULE_NAME}"
    # "close" must also succeed when the rule is already gone (for example
    # when "open" failed before). We LIST the rules and filter by name
    # instead of using "show": a missing rule then gives an empty result,
    # while a real error (expired login, network problem) fails loudly under
    # "set -e" and never leaves the rule open silently.
    existing="$(az postgres flexible-server firewall-rule list \
      --resource-group "$RESOURCE_GROUP" \
      --server-name "$PG_SERVER" \
      --query "[?name=='${RULE_NAME}'].name" --output tsv)"
    if [ -z "$existing" ]; then
      echo "Rule ${RULE_NAME} does not exist, nothing to do"
      exit 0
    fi
    # --yes: do not ask for confirmation (there is nobody to answer).
    az postgres flexible-server firewall-rule delete \
      --resource-group "$RESOURCE_GROUP" \
      --server-name "$PG_SERVER" \
      --name "$RULE_NAME" \
      --yes
    ;;
  *)
    echo "Usage: $0 open|close" >&2
    exit 2
    ;;
esac

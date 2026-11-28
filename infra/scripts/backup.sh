#!/usr/bin/env bash
# infra/scripts/backup.sh - back up the production database to Blob Storage
#
# What it does:
#   1. reads the database password from Key Vault,
#   2. dumps favorites_prod with pg_dump (from the postgres:17 image, so the
#      client version matches the server) into a temporary file,
#   3. checks the file is not empty,
#   4. uploads it as prod-<UTC timestamp>.dump to the container "backups",
#   5. deletes old backups, keeping the newest 10 (backups.py chooses which).
#
# Exit code: non-zero if anything fails BEFORE the upload is complete, so a
# workflow never destroys the environment after a failed backup.
#
# Needs: az CLI logged in, docker, python3, and the environment variables
#        PG_FQDN (server host name), KEY_VAULT (Key Vault name) and
#        TFSTATE_STORAGE_ACCOUNT (the shared storage account holding backups).
# The storage account has account keys disabled, so every az storage call
# uses --auth-mode login (the Entra ID identity of the OIDC login).

set -euo pipefail

: "${PG_FQDN:?PG_FQDN is not set}"
: "${KEY_VAULT:?KEY_VAULT is not set}"
: "${TFSTATE_STORAGE_ACCOUNT:?TFSTATE_STORAGE_ACCOUNT is not set}"

# Directory of this script, to find backups.py next to it.
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Temporary directory for the dump; removed on every exit (success or error).
# mktemp -d creates a private directory; "trap ... EXIT" runs the cleanup.
work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT

# The name carries the time the dump STARTED (taken before pg_dump runs).
blob_name="prod-$(date -u +%Y%m%dT%H%M%SZ).dump"
dump_file="$work_dir/$blob_name"

# The password goes into an environment variable, never onto a command line
# and never into the log.
PGPASSWORD="$(az keyvault secret show \
  --vault-name "$KEY_VAULT" \
  --name postgres-admin-password \
  --query value --output tsv)"
export PGPASSWORD

echo "Dumping favorites_prod from ${PG_FQDN}"
# "-e PGPASSWORD" without a value passes the variable from our environment
# into the container, so the password is not visible in the process list.
# -Fc = custom format (compressed, the format pg_restore reads).
# The dump goes to stdout and is redirected into the file on the runner.
docker run --rm -e PGPASSWORD -e PGSSLMODE=require postgres:17 \
  pg_dump -Fc -h "$PG_FQDN" -U favorites_admin -d favorites_prod \
  > "$dump_file"

# -s: file exists and is not empty. An empty dump means something went wrong.
if [ ! -s "$dump_file" ]; then
  echo "ERROR: dump file is empty, aborting" >&2
  exit 1
fi
echo "Dump size: $(wc -c < "$dump_file") bytes"

echo "Uploading ${blob_name}"
az storage blob upload \
  --auth-mode login \
  --account-name "$TFSTATE_STORAGE_ACCOUNT" \
  --container-name backups \
  --name "$blob_name" \
  --file "$dump_file" \
  --output none
echo "Backup uploaded"

# From here on the backup is safe. Pruning old backups is only housekeeping,
# so a failure there prints a warning and does NOT fail the script.
# Careful: when a function is called before "||" (or in an "if" condition),
# bash switches "set -e" OFF inside it. Errors would then NOT stop the
# function, and it would return only the status of its last command. That is
# why every step below ends with "|| return 1": each failure is explicit.
prune_old_backups() {
  local names old old_name
  names="$(az storage blob list \
    --auth-mode login \
    --account-name "$TFSTATE_STORAGE_ACCOUNT" \
    --container-name backups \
    --query "[].name" --output tsv)" || return 1
  old="$(printf '%s\n' "$names" | python3 "$script_dir/backups.py" to-delete)" || return 1
  # Loop over the names, one per line.
  while IFS= read -r old_name; do
    [ -z "$old_name" ] && continue
    echo "Deleting old backup ${old_name}"
    az storage blob delete \
      --auth-mode login \
      --account-name "$TFSTATE_STORAGE_ACCOUNT" \
      --container-name backups \
      --name "$old_name" \
      --output none || return 1
  done <<< "$old"
}
prune_old_backups || echo "WARNING: could not delete old backups (the new backup is fine)" >&2

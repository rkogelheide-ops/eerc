#!/usr/bin/env bash
# infra/scripts/restore.sh - restore the newest backup into both databases
#
# What it does:
#   1. finds the newest backup blob in the container "backups" (backups.py latest),
#   2. if there is none, prints a message and exits 0 (first start: empty databases),
#   3. otherwise downloads it and loads it with pg_restore into favorites_prod
#      and favorites_staging (staging starts with a copy of production data).
#
# Needs: az CLI logged in, docker, python3, and the environment variables
#        PG_FQDN, KEY_VAULT, TFSTATE_STORAGE_ACCOUNT.
# The storage account has account keys disabled: az storage uses --auth-mode login.

set -euo pipefail

: "${PG_FQDN:?PG_FQDN is not set}"
: "${KEY_VAULT:?KEY_VAULT is not set}"
: "${TFSTATE_STORAGE_ACCOUNT:?TFSTATE_STORAGE_ACCOUNT is not set}"

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# List all blob names and let backups.py pick the newest backup.
# It prints nothing if there is no backup.
latest="$(az storage blob list \
  --auth-mode login \
  --account-name "$TFSTATE_STORAGE_ACCOUNT" \
  --container-name backups \
  --query "[].name" --output tsv | python3 "$script_dir/backups.py" latest)"

if [ -z "$latest" ]; then
  echo "No backup yet, starting with empty databases"
  exit 0
fi
echo "Restoring from ${latest}"

# Temporary directory for the download; removed on every exit.
work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT

az storage blob download \
  --auth-mode login \
  --account-name "$TFSTATE_STORAGE_ACCOUNT" \
  --container-name backups \
  --name "$latest" \
  --file "$work_dir/backup.dump" \
  --output none

# Password only via environment variable, never printed.
PGPASSWORD="$(az keyvault secret show \
  --vault-name "$KEY_VAULT" \
  --name postgres-admin-password \
  --query value --output tsv)"
export PGPASSWORD

# The same dump is loaded into both databases.
for database in favorites_prod favorites_staging; do
  echo "Restoring into ${database}"
  # "-v ...:ro" mounts the dump read-only into the container.
  # --clean --if-exists drops existing objects first (harmless notices such
  # as "does not exist" may appear).
  # Azure's admin user is NOT a superuser, so some statements in the dump
  # would fail with "must be owner": --no-owner skips ownership changes,
  # --no-acl (same as --no-privileges) skips GRANT/REVOKE, and --no-comments
  # skips COMMENT ON (e.g. on the extension plpgsql). Real errors stay fatal:
  # pg_restore's exit code decides and, because of "set -e", stops the script.
  docker run --rm -e PGPASSWORD -e PGSSLMODE=require \
    -v "$work_dir/backup.dump:/backup.dump:ro" postgres:17 \
    pg_restore --clean --if-exists --no-owner --no-acl --no-comments \
      -h "$PG_FQDN" -U favorites_admin -d "$database" /backup.dump
done
echo "Restore finished"

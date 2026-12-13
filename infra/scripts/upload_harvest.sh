#!/usr/bin/env bash
# upload_harvest.sh - upload one harvest folder (or the Wikidata cache) to Blob Storage
#
# Usage:
#   bash infra/scripts/upload_harvest.sh <storage_account> <data_dir> <YYYY-MM-DD> [<source> ...]
#   bash infra/scripts/upload_harvest.sh <storage_account> --wikidata-cache <cache_dir>
#
# Harvest mode uploads exactly the files the importers read (catalogue/harvest_store.py,
# REQUIRED_FILES) from <data_dir> to harvest/<YYYY-MM-DD>/. A harvest folder is
# written once: if anything already exists under that date, nothing is uploaded.
# With sources (e.g. "sbn"), only their files are uploaded (REQUIRED_FILES named
# <source>_...): a new harvest of one source gets its own date folder, and the
# import job reads it with that date. Without sources, the files of every source
# except sbn are uploaded: the SBN harvest has its own folder (D:/catalogue-data/sbn)
# and is always uploaded by name.
# All checks run before the first upload. If an upload breaks off halfway,
# the folder is incomplete and the script refuses it from then on: delete the
# partial folder in the portal (nothing has imported it, the job checks for
# all files first) or upload under a new date.
#
# Cache mode uploads the files of <cache_dir> missing in the container
# "wikidata-cache" (same relative paths, e.g. gnd/<id>.json). Existing blobs
# are never overwritten.
#
# Signs in as you ("az login"); you need Storage Blob Data Contributor on the
# account (the bootstrap stack grants it to the owner).

set -euo pipefail

# Keep in sync with REQUIRED_FILES in catalogue/harvest_store.py.
REQUIRED_FILES=(
  slub_index.json
  slub_persons.jsonl
  dnb_records_full.jsonl
  bnf_records.jsonl
  discogs_shellac_v2.jsonl
  sbn_records.jsonl
  sbn_done.json
)

die() { echo "error: $*" >&2; exit 1; }

[ $# -ge 3 ] || die "usage: $0 <storage_account> <data_dir> <YYYY-MM-DD> [<source> ...] | $0 <storage_account> --wikidata-cache <cache_dir>"
account="$1"

if [ "$2" = "--wikidata-cache" ]; then
  cache_dir="$3"
  [ -d "$cache_dir" ] || die "cache folder not found: $cache_dir"
  existing="$(az storage blob list --account-name "$account" --container-name wikidata-cache \
    --auth-mode login --num-results '*' --query "[].name" --output tsv)"
  # Copy only the missing files into a staging folder (same relative paths)
  # and upload that folder in one batch: one az call per file would take
  # an hour for a few thousand cache files.
  staging="$(mktemp -d)"
  trap 'rm -rf "$staging"' EXIT
  count=0
  while IFS= read -r -d '' file; do
    name="${file#"$cache_dir"/}"
    if ! grep -qxF "$name" <<< "$existing"; then
      mkdir -p "$staging/$(dirname "$name")"
      cp "$file" "$staging/$name"
      count=$((count + 1))
    fi
  done < <(find "$cache_dir" -type f -print0)
  if [ "$count" -gt 0 ]; then
    az storage blob upload-batch --account-name "$account" --destination wikidata-cache \
      --auth-mode login --source "$staging" --no-progress --only-show-errors --output none
  fi
  echo "uploaded $count new cache files"
  exit 0
fi

data_dir="$2"
date="$3"
shift 3
if [ $# -gt 0 ]; then
  selected=()
  for f in "${REQUIRED_FILES[@]}"; do
    for source in "$@"; do
      [[ "$f" == "${source}_"* ]] && selected+=("$f")
    done
  done
  [ ${#selected[@]} -gt 0 ] || die "no files for source(s): $*"
  REQUIRED_FILES=("${selected[@]}")
else
  selected=()
  for f in "${REQUIRED_FILES[@]}"; do
    [[ "$f" == sbn_* ]] || selected+=("$f")
  done
  REQUIRED_FILES=("${selected[@]}")
fi

[[ "$date" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || die "date must be YYYY-MM-DD, got '$date'"

missing=()
for f in "${REQUIRED_FILES[@]}"; do
  [ -f "$data_dir/$f" ] || missing+=("$f")
done
[ ${#missing[@]} -eq 0 ] || die "missing in $data_dir: ${missing[*]}"

existing="$(az storage blob list --account-name "$account" --container-name harvest \
  --auth-mode login --prefix "$date/" --num-results 1 --only-show-errors --query "[].name" --output tsv)"
[ -z "$existing" ] || die "harvest/$date/ already exists; harvest folders are written once, choose a new date"

for f in "${REQUIRED_FILES[@]}"; do
  echo "uploading $f"
  az storage blob upload --account-name "$account" --container-name harvest \
    --auth-mode login --name "$date/$f" --file "$data_dir/$f" --no-progress --only-show-errors --output none
done

az storage blob list --account-name "$account" --container-name harvest \
  --auth-mode login --prefix "$date/" --query "[].{name:name, bytes:properties.contentLength}" --output table

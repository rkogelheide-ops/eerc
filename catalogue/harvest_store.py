"""Harvest files in Azure Blob Storage.

Layout of the container "harvest": one folder per harvest date, never changed
after upload, with the file names the importers read:

    harvest/2026-11-30/slub_index.json
    harvest/2026-11-30/dnb_records_full.jsonl
    ...

The Wikidata cache lives in its own container ("wikidata-cache"), because the
job needs write access to the cache but only read access to the harvests, and
Blob Storage roles cannot be limited to a path.
"""

import os
import re
from pathlib import Path

HARVEST_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Files each importer reads from its data folder (see catalogue/importers/*.read).
REQUIRED_FILES: dict[str, tuple[str, ...]] = {
    "slub": ("slub_index.json", "slub_persons.jsonl"),
    "dnb": ("dnb_records_full.jsonl",),
    "bnf": ("bnf_records.jsonl",),
    "discogs": ("discogs_shellac_v2.jsonl",),
    "sbn": ("sbn_records.jsonl", "sbn_done.json"),
}


class HarvestError(RuntimeError):
    """The requested harvest cannot be used; nothing has been imported."""


def container_client(container: str):
    """Client for one container of the account in HARVEST_ACCOUNT_URL.

    Signs in with DefaultAzureCredential: in Azure the job's managed identity
    (AZURE_CLIENT_ID names the user-assigned one), on a laptop "az login".
    """
    from azure.identity import DefaultAzureCredential
    from azure.storage.blob import ContainerClient

    account_url = os.environ.get("HARVEST_ACCOUNT_URL")
    if not account_url:
        raise HarvestError("HARVEST_ACCOUNT_URL is not set")
    return ContainerClient(account_url, container, credential=DefaultAzureCredential())


def download_harvest(client, date: str, source: str, dest: Path) -> list[Path]:
    """Download the files `source` needs from folder `date` into dest.

    Every required file is checked before the first download, so a wrong date
    or an incomplete folder fails without side effects. A failed download
    raises HarvestError as well: the caller imports only a complete set.
    """
    if not HARVEST_DATE.match(date):
        raise HarvestError(f"harvest date must be YYYY-MM-DD, got {date!r}")
    if source not in REQUIRED_FILES:
        raise HarvestError(f"unknown source {source!r}")
    present = {b.name for b in client.list_blobs(name_starts_with=f"{date}/")}
    missing = [f for f in REQUIRED_FILES[source] if f"{date}/{f}" not in present]
    if missing:
        raise HarvestError(f"harvest {date} lacks {', '.join(missing)} for source {source}")

    paths = []
    for file_name in REQUIRED_FILES[source]:
        target = Path(dest) / file_name
        try:
            with open(target, "wb") as stream:
                client.download_blob(f"{date}/{file_name}").readinto(stream)
        except Exception as exc:
            raise HarvestError(f"download of {date}/{file_name} failed: {exc}") from exc
        paths.append(target)
    return paths


def _local_files(root: Path) -> dict[str, Path]:
    return {p.relative_to(root).as_posix(): p for p in Path(root).rglob("*") if p.is_file()}


def sync_down(client, dest: Path, prefix: str = "", exclude_prefix: str = "", skip=None) -> int:
    """Copy every blob (with the name prefix, without the excluded one) missing under dest; return the count.

    skip(name), if given, leaves out further blobs.
    """
    local = _local_files(dest)
    count = 0
    for blob in client.list_blobs(name_starts_with=prefix or None):
        if (exclude_prefix and blob.name.startswith(exclude_prefix)) or (skip and skip(blob.name)):
            continue
        if blob.name in local:
            continue
        target = Path(dest) / blob.name
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as stream:
            client.download_blob(blob.name).readinto(stream)
        count += 1
    return count


def sync_up(client, src: Path, prefix: str = "", exclude_prefix: str = "", replace=()) -> int:
    """Upload every file under src (with the name prefix, without the excluded one) missing in the container.

    The names in `replace` (files that change, such as a cache map) are uploaded even if present.
    """
    remote = {b.name for b in client.list_blobs(name_starts_with=prefix or None)}
    count = 0
    for name, path in sorted(_local_files(src).items()):
        if ((name in remote and name not in replace) or not name.startswith(prefix)
                or (exclude_prefix and name.startswith(exclude_prefix))):
            continue
        with open(path, "rb") as stream:
            client.upload_blob(name, stream, overwrite=name in replace)
        count += 1
    return count

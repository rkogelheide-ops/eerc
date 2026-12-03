"""The shared copy of the authority store in Blob Storage, under authorities/.

Downloads remember each file's ETag; uploads replace a file only if it did not change
since (conditional upload). If another writer changed it, both versions are merged per ID
(the entry fetched later wins) and the upload is tried again.
"""

import json
import logging
from pathlib import Path
from typing import Iterable

from azure.core import MatchConditions
from azure.core.exceptions import ResourceExistsError, ResourceModifiedError

from catalogue.authorities.store import KINDS, AuthorityStore, merge_entries

log = logging.getLogger(__name__)
PREFIX = "authorities/"
FILES = tuple(AuthorityStore.file_name(kind) for kind in KINDS)


class StoreConflict(Exception):
    """Another writer kept changing a store file while this run tried to upload it."""


def _download_one(client, name: str) -> tuple[bytes, str]:
    download = client.download_blob(PREFIX + name)
    return download.readall(), download.properties.etag


def download(client, folder: Path) -> dict[str, str | None]:
    """Copy the store files into folder (replacing local ones); file name -> ETag, None if absent."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    present = {b.name[len(PREFIX):] for b in client.list_blobs(name_starts_with=PREFIX)}
    etags: dict[str, str | None] = {}
    for name in FILES:
        if name not in present:
            etags[name] = None
            continue
        data, etags[name] = _download_one(client, name)
        (folder / name).write_bytes(data)
    return etags


def upload(client, folder: Path, etags: dict[str, str | None], names: Iterable[str],
           max_conflicts: int = 3) -> dict[str, str | None]:
    """Upload the named files conditionally; returns the updated ETags."""
    folder = Path(folder)
    etags = dict(etags)
    for name in names:
        path = folder / name
        for _attempt in range(max_conflicts):
            etag = etags.get(name)
            # BlobClient.upload_blob returns the new properties (with the ETag);
            # ContainerClient.upload_blob would return only a client of the blob.
            blob = client.get_blob_client(PREFIX + name)
            try:
                if etag is None:
                    result = blob.upload_blob(path.read_bytes(), overwrite=False)
                else:
                    result = blob.upload_blob(path.read_bytes(), overwrite=True, etag=etag,
                                              match_condition=MatchConditions.IfNotModified)
                etags[name] = result["etag"]
                break
            except (ResourceModifiedError, ResourceExistsError):
                log.warning("%s changed in Blob Storage since it was read: merging and uploading again", name)
                data, etags[name] = _download_one(client, name)
                ours = json.loads(path.read_text(encoding="utf-8"))
                path.write_text(json.dumps(merge_entries(ours, json.loads(data)), ensure_ascii=False,
                                           sort_keys=True), encoding="utf-8")
        else:
            raise StoreConflict(f"{name}: changed by another writer {max_conflicts} times in a row; "
                                "the answers are in the local copy, start the run again")
    return etags

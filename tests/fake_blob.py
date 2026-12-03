"""In-memory stand-in for azure.storage.blob.ContainerClient (only what the code uses).

Models ETags like Blob Storage: every write gives the blob a new ETag, and an upload
with etag=... and MatchConditions.IfNotModified fails when the blob changed since.
"""

from datetime import datetime, timezone
from itertools import count
from types import SimpleNamespace

from azure.core import MatchConditions
from azure.core.exceptions import ResourceExistsError, ResourceModifiedError


class BlobExists(ResourceExistsError, FileExistsError):
    """Raised for an upload without overwrite onto an existing blob (both names, as callers expect either)."""


class FakeDownload:
    def __init__(self, data: bytes, etag: str):
        self._data = data
        self.properties = SimpleNamespace(etag=etag)

    def readall(self) -> bytes:
        return self._data

    def readinto(self, stream) -> int:
        stream.write(self._data)
        return len(self._data)


class FakeClient:
    def __init__(self, blobs: dict[str, bytes], modified: datetime | None = None):
        self._counter = count(1)
        self.blobs: dict[str, bytes] = {}
        self._etags: dict[str, str] = {}
        self.modified = modified or datetime(2026, 12, 1, tzinfo=timezone.utc)
        for name, data in blobs.items():
            self._write(name, data)
        self.downloaded: list[str] = []
        self.uploaded: list[str] = []
        self._fail: set[str] = set()
        self._touch_always: set[str] = set()

    def _write(self, name: str, data: bytes) -> None:
        self.blobs[name] = data
        self._etags[name] = f'"0x{next(self._counter)}"'

    def etag(self, name: str) -> str:
        """The blob's ETag; blobs that tests put into .blobs directly get one on first use."""
        if name not in self._etags:
            self._etags[name] = f'"0x{next(self._counter)}"'
        return self._etags[name]

    def touch(self, name: str, data: bytes) -> None:
        """Another writer changes the blob."""
        self._write(name, data)

    def touch_on_every_upload(self, name: str) -> None:
        """Another writer changes the blob right before every conditional upload."""
        self._touch_always.add(name)

    def fail_on(self, file_name: str) -> None:
        """Make downloads of any blob ending in file_name raise, like a broken connection."""
        self._fail.add(file_name)

    def list_blobs(self, name_starts_with: str | None = None):
        for name in sorted(self.blobs):
            if name_starts_with is None or name.startswith(name_starts_with):
                yield SimpleNamespace(name=name, size=len(self.blobs[name]), etag=self.etag(name),
                                      last_modified=self.modified)

    def download_blob(self, name: str):
        if any(name.endswith(f) for f in self._fail):
            raise OSError(f"connection reset while downloading {name}")
        if name not in self.blobs:
            raise KeyError(name)
        self.downloaded.append(name)
        return FakeDownload(self.blobs[name], self.etag(name))

    def get_blob_client(self, name: str) -> "FakeBlobClient":
        return FakeBlobClient(self, name)

    def upload_blob(self, name: str, data, overwrite: bool = False, etag: str | None = None,
                    match_condition=None) -> "FakeBlobClient":
        """Like ContainerClient.upload_blob: returns a client of the new blob, not its properties."""
        self._upload(name, data, overwrite, etag, match_condition)
        return FakeBlobClient(self, name)

    def _upload(self, name: str, data, overwrite: bool, etag: str | None, match_condition) -> dict:
        if name in self._touch_always and name in self.blobs:
            self._write(name, self.blobs[name])
        if name in self.blobs and not overwrite:
            raise BlobExists(name)
        current = self.etag(name) if name in self.blobs else None
        if match_condition == MatchConditions.IfNotModified and current != etag:
            raise ResourceModifiedError(f"{name} was modified")
        self._write(name, data.read() if hasattr(data, "read") else data)
        self.uploaded.append(name)
        return {"etag": self._etags[name]}


class FakeBlobClient:
    """Like BlobClient: its upload_blob returns the new properties (etag, last_modified)."""

    def __init__(self, container: FakeClient, name: str):
        self.container, self.blob_name = container, name

    def upload_blob(self, data, overwrite: bool = False, etag: str | None = None, match_condition=None) -> dict:
        return self.container._upload(self.blob_name, data, overwrite, etag, match_condition)

"""In-memory stand-in for azure.storage.blob.ContainerClient (only what harvest_store uses)."""

from types import SimpleNamespace


class FakeDownload:
    def __init__(self, data: bytes):
        self._data = data

    def readall(self) -> bytes:
        return self._data

    def readinto(self, stream) -> int:
        stream.write(self._data)
        return len(self._data)


class FakeClient:
    def __init__(self, blobs: dict[str, bytes]):
        self.blobs = dict(blobs)
        self.downloaded: list[str] = []
        self.uploaded: list[str] = []
        self._fail: set[str] = set()

    def fail_on(self, file_name: str) -> None:
        """Make downloads of any blob ending in file_name raise, like a broken connection."""
        self._fail.add(file_name)

    def list_blobs(self, name_starts_with: str | None = None):
        for name in sorted(self.blobs):
            if name_starts_with is None or name.startswith(name_starts_with):
                yield SimpleNamespace(name=name, size=len(self.blobs[name]))

    def download_blob(self, name: str):
        if any(name.endswith(f) for f in self._fail):
            raise OSError(f"connection reset while downloading {name}")
        if name not in self.blobs:
            raise KeyError(name)
        self.downloaded.append(name)
        return FakeDownload(self.blobs[name])

    def upload_blob(self, name: str, data, overwrite: bool = False):
        if name in self.blobs and not overwrite:
            raise FileExistsError(name)
        self.blobs[name] = data.read() if hasattr(data, "read") else data
        self.uploaded.append(name)

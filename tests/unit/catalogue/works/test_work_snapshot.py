# The GND works snapshot: fetch (network), Blob up/download, read back (catalogue.works.snapshot).

import gzip
import io
import json

import pytest

from catalogue.works import snapshot
from tests.catalogue_helpers import FIXTURES
from tests.fake_blob import FakeClient

LINES = (FIXTURES / "works" / "gnd_works.jsonl").read_bytes().splitlines(keepends=True)


class FakeResponse(io.BytesIO):
    def __init__(self, lines, break_after=None):
        super().__init__(b"".join(lines))
        self.break_after = break_after
        self.reads = 0

    def readline(self, *args):
        self.reads += 1
        if self.break_after is not None and self.reads > self.break_after:
            raise ConnectionResetError("stream broke")
        return super().readline(*args)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_fetch_writes_snapshot_and_marker(tmp_path):
    n = snapshot.fetch_gnd(tmp_path, opener=lambda request, timeout=None: FakeResponse(LINES[:3]), sleep=lambda s: None)
    assert n == 3
    with gzip.open(tmp_path / snapshot.SNAPSHOT_FILE, "rt", encoding="utf-8") as f:
        assert len(f.readlines()) == 3
    marker = json.loads((tmp_path / snapshot.MARKER_FILE).read_text())
    assert marker["records"] == 3 and marker["fetched"]


def test_broken_stream_writes_nothing(tmp_path):
    calls = []

    def opener(request, timeout=None):
        calls.append(1)
        return FakeResponse(LINES, break_after=2)

    with pytest.raises(ConnectionResetError):
        snapshot.fetch_gnd(tmp_path, opener=opener, sleep=lambda s: None)
    assert len(calls) == 4                          # first try + 3 retries
    assert not (tmp_path / snapshot.SNAPSHOT_FILE).exists()
    assert not (tmp_path / snapshot.MARKER_FILE).exists()


def test_upload_then_download_round_trip(tmp_path):
    snapshot.fetch_gnd(tmp_path / "up", opener=lambda request, timeout=None: FakeResponse(LINES), sleep=lambda s: None)
    client = FakeClient({})
    snapshot.upload(client, tmp_path / "up")
    assert client.uploaded[-1] == snapshot.PREFIX + snapshot.MARKER_FILE   # marker last
    path = snapshot.download(client, tmp_path / "down")
    works = list(snapshot.read_gnd(path))
    assert len(works) == len(LINES) - 1             # the Faust drama is not a musical work
    assert {w.external_id for w in works} >= {"300122241", "300122233"}


def test_download_without_marker_raises(tmp_path):
    client = FakeClient({snapshot.PREFIX + snapshot.SNAPSHOT_FILE: gzip.compress(b"")})
    with pytest.raises(snapshot.SnapshotMissing):
        snapshot.download(client, tmp_path)

# The GND works snapshot: fetch (network), Blob up/download, read back (catalogue.works.snapshot).

import gzip
import http.client
import io
import json

import pytest

from catalogue.works import snapshot
from tests.catalogue_helpers import FIXTURES
from tests.fake_blob import FakeClient

LINES = (FIXTURES / "works" / "gnd_works.jsonl").read_bytes().splitlines(keepends=True)


class FakeResponse(io.BytesIO):
    def __init__(self, lines, break_after=None, error=ConnectionResetError("stream broke")):
        super().__init__(b"".join(lines))
        self.break_after = break_after
        self.error = error
        self.reads = 0

    def readline(self, *args):
        self.reads += 1
        if self.break_after is not None and self.reads > self.break_after:
            raise self.error
        return super().readline(*args)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def lobid(stream, total=None, calls=None):
    """A fake urlopen: the count request gets totalItems, the stream request a fresh stream()."""
    def opener(request, timeout=None):
        if "size=0" in request.full_url:
            return FakeResponse([json.dumps({"totalItems": total}).encode()])
        if calls is not None:
            calls.append(1)
        return stream()
    return opener


def fetch(tmp_path, stream, total):
    return snapshot.fetch_gnd(tmp_path, opener=lobid(stream, total), sleep=lambda s: None)


def test_fetch_writes_snapshot_and_marker(tmp_path):
    n = fetch(tmp_path, lambda: FakeResponse(LINES[:3]), 3)
    assert n == 3
    with gzip.open(tmp_path / snapshot.SNAPSHOT_FILE, "rt", encoding="utf-8") as f:
        assert len(f.readlines()) == 3
    marker = json.loads((tmp_path / snapshot.MARKER_FILE).read_text())
    assert marker["records"] == 3 and marker["fetched"]


def test_broken_stream_writes_nothing(tmp_path):
    calls = []
    with pytest.raises(ConnectionResetError):
        snapshot.fetch_gnd(tmp_path, opener=lobid(lambda: FakeResponse(LINES, break_after=2), len(LINES), calls),
                           sleep=lambda s: None)
    assert len(calls) == 4                          # first try + 3 retries
    assert not (tmp_path / snapshot.SNAPSHOT_FILE).exists()
    assert not (tmp_path / snapshot.MARKER_FILE).exists()


def test_upload_then_download_round_trip(tmp_path):
    fetch(tmp_path / "up", lambda: FakeResponse(LINES), len(LINES))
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


def assert_nothing_written(tmp_path):
    assert not (tmp_path / snapshot.SNAPSHOT_FILE).exists()
    assert not (tmp_path / snapshot.MARKER_FILE).exists()


def test_stream_cut_mid_line_without_error_is_broken(tmp_path):
    # http.client returns the partial last line and then b"" when a Content-Length body is cut.
    cut = LINES[:3] + [LINES[3][:40]]
    with pytest.raises(snapshot.StreamBroken):
        fetch(tmp_path, lambda: FakeResponse(cut), len(LINES))
    assert_nothing_written(tmp_path)


def test_stream_ending_early_at_a_line_end_is_broken(tmp_path):
    with pytest.raises(snapshot.StreamBroken):
        fetch(tmp_path, lambda: FakeResponse(LINES[:3]), len(LINES))
    assert_nothing_written(tmp_path)


def test_broken_chunked_stream_is_retried(tmp_path):
    attempts = []

    def stream():
        attempts.append(1)
        if len(attempts) == 1:
            return FakeResponse(LINES, break_after=2, error=http.client.IncompleteRead(b""))
        return FakeResponse(LINES)

    assert fetch(tmp_path, stream, len(LINES)) == len(LINES)
    assert len(attempts) == 2

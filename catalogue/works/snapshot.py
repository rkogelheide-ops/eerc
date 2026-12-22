"""The GND works snapshot: all GND musical works as one gzip JSON-lines file.

External data is an input (AGENTS.md): fetch_gnd() is the only code of the work level that
talks to lobid. The job `fetch-gnd-works` runs it and uploads the result to Blob Storage
(container WIKIDATA_CACHE_CONTAINER, default "wikidata-cache", next to the authority
store), under works/. `load-works` downloads it and reads it; no other step asks lobid.

Streaming, markers and Blob Storage: catalogue.gnd_snapshots (shared with the persons
snapshot of #136).
"""

import gzip
import json
import time
import urllib.request
from pathlib import Path
from typing import Iterator

from catalogue import gnd_snapshots
from catalogue.gnd_snapshots import RETRIES, TOLERANCE, USER_AGENT, SnapshotMissing, StreamBroken  # noqa: F401
from catalogue.works.gnd import from_lobid
from catalogue.works.model import AnchorWork

GND_URL = "https://lobid.org/gnd/search?q=*&filter=type:MusicalWork&format=jsonl"
COUNT_URL = "https://lobid.org/gnd/search?q=*&filter=type:MusicalWork&format=json&size=0"
PREFIX = "works/"
SNAPSHOT_FILE = "gnd-musical-works.jsonl.gz"
MARKER_FILE = "gnd-musical-works.done.json"
WORKS = gnd_snapshots.Spec(label="fetch-gnd-works", url=GND_URL, count_url=COUNT_URL, prefix=PREFIX,
                           file=SNAPSHOT_FILE, marker=MARKER_FILE)


def fetch_gnd(dest: Path, opener=urllib.request.urlopen, sleep=time.sleep) -> int:
    """Stream all GND musical works from lobid into dest; returns the record count
    (catalogue.gnd_snapshots.fetch: retried as a whole, file and marker only when complete)."""
    return gnd_snapshots.fetch(WORKS, dest, opener=opener, sleep=sleep)


def upload(client, folder: Path) -> None:
    """Upload snapshot and marker (marker last) to works/ in the container."""
    gnd_snapshots.upload(WORKS, client, folder)


def download(client, folder: Path) -> Path:
    """Download the snapshot into folder; returns its path. SnapshotMissing without a marker."""
    return gnd_snapshots.download(WORKS, client, folder)


def require_complete(path: Path) -> None:
    """SnapshotMissing unless the snapshot at path has its marker next to it."""
    gnd_snapshots.require_complete(WORKS, path)


def count_records(path: Path) -> int:
    """The record count the marker states."""
    return gnd_snapshots.count_records(WORKS, path)


def read_gnd(path: Path) -> Iterator[AnchorWork]:
    """The musical works of a snapshot file, streamed."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                work = from_lobid(json.loads(line))
                if work is not None:
                    yield work

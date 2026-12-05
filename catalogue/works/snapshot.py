"""The GND works snapshot: all GND musical works as one gzip JSON-lines file.

External data is an input (AGENTS.md): fetch_gnd() is the only code of the work level that
talks to lobid. The job `fetch-gnd-works` runs it and uploads the result to Blob Storage
(container WIKIDATA_CACHE_CONTAINER, default "wikidata-cache", next to the authority
store), under works/. `load-works` downloads it and reads it; no other step asks lobid.

A snapshot is complete only with its marker file, written after the stream ended cleanly
and uploaded last, so a broken fetch never leaves a half file that looks usable. A stream
counts as broken when a line is not valid JSON (http.client returns a cut last line
without an error) or when it holds fewer records than lobid's totalItems (minus
TOLERANCE, as the GND changes while the stream runs).
"""

import gzip
import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from typing import Iterator

from catalogue.works.gnd import from_lobid
from catalogue.works.model import AnchorWork

log = logging.getLogger("catalogue.works.snapshot")

GND_URL = "https://lobid.org/gnd/search?q=*&filter=type:MusicalWork&format=jsonl"
COUNT_URL = "https://lobid.org/gnd/search?q=*&filter=type:MusicalWork&format=json&size=0"
TOLERANCE = 0.005
USER_AGENT = "eerc/0.1"
PREFIX = "works/"
SNAPSHOT_FILE = "gnd-musical-works.jsonl.gz"
MARKER_FILE = "gnd-musical-works.done.json"
RETRIES = 3
LOG_EVERY = 50_000


class SnapshotMissing(RuntimeError):
    """No complete GND works snapshot in Blob Storage: run fetch-gnd-works first."""


class StreamBroken(OSError):
    """The lobid stream ended early or with a cut line (retried like a connection error)."""


def _expected(opener) -> int:
    request = urllib.request.Request(COUNT_URL, headers={"User-Agent": USER_AGENT})
    with opener(request, timeout=60) as response:
        return int(json.loads(response.read())["totalItems"])


def _fetch_once(dest: Path, opener) -> int:
    part = dest / (SNAPSHOT_FILE + ".part")
    request = urllib.request.Request(GND_URL, headers={"User-Agent": USER_AGENT})
    n = 0
    started = time.monotonic()
    try:
        expected = _expected(opener)
        with opener(request, timeout=300) as response, gzip.open(part, "wb") as out:
            while line := response.readline():
                if line.strip():
                    try:
                        json.loads(line)
                    except ValueError:
                        raise StreamBroken(f"cut or invalid line after {n:,} records") from None
                    out.write(line if line.endswith(b"\n") else line + b"\n")
                    n += 1
                    if n % LOG_EVERY == 0:
                        log.info("fetch-gnd-works: %s records, %.0f s", f"{n:,}", time.monotonic() - started)
        if n < expected * (1 - TOLERANCE):
            raise StreamBroken(f"stream ended after {n:,} of {expected:,} records")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    part.replace(dest / SNAPSHOT_FILE)
    return n


def fetch_gnd(dest: Path, opener=urllib.request.urlopen, sleep=time.sleep) -> int:
    """Stream all GND musical works from lobid into dest; returns the record count.

    The whole stream is tried again (up to RETRIES times, with back-off) on an HTTP or
    connection error or a broken stream; the snapshot file and its marker exist only after
    a complete stream.
    """
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for attempt in range(RETRIES + 1):
        try:
            n = _fetch_once(dest, opener)
            break
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            if attempt == RETRIES:
                raise
            log.warning("fetch-gnd-works: attempt %d failed (%s), retrying", attempt + 1, exc)
            sleep(60 * (attempt + 1))
    (dest / MARKER_FILE).write_text(json.dumps({"records": n, "fetched": date.today().isoformat()}))
    log.info("fetch-gnd-works: %s records", f"{n:,}")
    return n


def upload(client, folder: Path) -> None:
    """Upload snapshot and marker (marker last) to works/ in the container."""
    folder = Path(folder)
    for name in (SNAPSHOT_FILE, MARKER_FILE):
        with open(folder / name, "rb") as f:
            client.upload_blob(PREFIX + name, f, overwrite=True)


def download(client, folder: Path) -> Path:
    """Download the snapshot into folder; returns its path. SnapshotMissing without a marker."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    present = {b.name for b in client.list_blobs(name_starts_with=PREFIX)}
    if PREFIX + MARKER_FILE not in present or PREFIX + SNAPSHOT_FILE not in present:
        raise SnapshotMissing("no complete GND works snapshot in Blob Storage; run fetch-gnd-works")
    for name in (SNAPSHOT_FILE, MARKER_FILE):       # marker last, as in upload()
        with open(folder / name, "wb") as f:
            client.download_blob(PREFIX + name).readinto(f)
    return folder / SNAPSHOT_FILE


def require_complete(path: Path) -> None:
    """SnapshotMissing unless the snapshot at path has its marker next to it."""
    path = Path(path)
    if not path.exists() or not (path.parent / MARKER_FILE).exists():
        raise SnapshotMissing(f"{path} is missing or incomplete (no {MARKER_FILE})")


def count_records(path: Path) -> int:
    """The record count the marker states."""
    return json.loads((Path(path).parent / MARKER_FILE).read_text())["records"]


def read_gnd(path: Path) -> Iterator[AnchorWork]:
    """The musical works of a snapshot file, streamed."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                work = from_lobid(json.loads(line))
                if work is not None:
                    yield work

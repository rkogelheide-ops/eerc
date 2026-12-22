"""GND snapshots: a lobid search streamed as JSON lines into one gzip file in Blob Storage.

External data is an input (AGENTS.md): a snapshot job is the only code that asks lobid for
it, and a build only reads the file. Two snapshots exist:

- the GND musical works (catalogue.works.snapshot, job fetch-gnd-works);
- PERSONS, the GND's music persons (#136, job fetch-gnd-persons): persons of the subject
  category 14.4p (music) or with a music occupation, reduced to what the name match needs.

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
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Iterator

from catalogue.authorities.clients import _first_date, gnd_preferred_name

log = logging.getLogger("catalogue.gnd_snapshots")

TOLERANCE = 0.005
USER_AGENT = "eerc/0.1"
RETRIES = 3
LOG_EVERY = 50_000
LOBID_SEARCH = "https://lobid.org/gnd/search"


class SnapshotMissing(RuntimeError):
    """No complete snapshot: run its fetch job first."""


class StreamBroken(OSError):
    """The lobid stream ended early or with a cut line (retried like a connection error)."""


@dataclass(frozen=True)
class Spec:
    label: str                     # the job name, for log lines and messages
    url: str                       # the JSON-lines stream
    count_url: str                 # the same search with size=0, for totalItems
    prefix: str                    # folder in the container
    file: str
    marker: str
    reduce: Callable[[dict], dict] | None = None   # keep only these fields of each record


def _search_url(query: str, filter_: str, fmt: str, size: int | None = None) -> str:
    params = {"q": query, "filter": filter_, "format": fmt}
    if size is not None:
        params["size"] = size
    return f"{LOBID_SEARCH}?{urllib.parse.urlencode(params)}"


def _expected(spec: Spec, opener) -> int:
    request = urllib.request.Request(spec.count_url, headers={"User-Agent": USER_AGENT})
    with opener(request, timeout=60) as response:
        return int(json.loads(response.read())["totalItems"])


def _fetch_once(spec: Spec, dest: Path, opener) -> int:
    part = dest / (spec.file + ".part")
    request = urllib.request.Request(spec.url, headers={"User-Agent": USER_AGENT})
    n = 0
    started = time.monotonic()
    try:
        expected = _expected(spec, opener)
        with opener(request, timeout=300) as response, gzip.open(part, "wb") as out:
            while line := response.readline():
                if line.strip():
                    try:
                        record = json.loads(line)
                    except ValueError:
                        raise StreamBroken(f"cut or invalid line after {n:,} records") from None
                    if spec.reduce is not None:
                        line = json.dumps(spec.reduce(record), ensure_ascii=False).encode()
                    out.write(line if line.endswith(b"\n") else line + b"\n")
                    n += 1
                    if n % LOG_EVERY == 0:
                        log.info("%s: %s records, %.0f s", spec.label, f"{n:,}", time.monotonic() - started)
        if n < expected * (1 - TOLERANCE):
            raise StreamBroken(f"stream ended after {n:,} of {expected:,} records")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    part.replace(dest / spec.file)
    return n


def fetch(spec: Spec, dest: Path, opener=urllib.request.urlopen, sleep=time.sleep) -> int:
    """Stream the snapshot into dest; returns the record count.

    The whole stream is tried again (up to RETRIES times, with back-off) on an HTTP or
    connection error or a broken stream; the snapshot file and its marker exist only after
    a complete stream.
    """
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for attempt in range(RETRIES + 1):
        try:
            n = _fetch_once(spec, dest, opener)
            break
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            if attempt == RETRIES:
                raise
            log.warning("%s: attempt %d failed (%s), retrying", spec.label, attempt + 1, exc)
            sleep(60 * (attempt + 1))
    (dest / spec.marker).write_text(json.dumps({"records": n, "fetched": date.today().isoformat()}))
    log.info("%s: %s records", spec.label, f"{n:,}")
    return n


def upload(spec: Spec, client, folder: Path) -> None:
    """Upload snapshot and marker (marker last) to the spec's prefix in the container."""
    folder = Path(folder)
    for name in (spec.file, spec.marker):
        with open(folder / name, "rb") as f:
            client.upload_blob(spec.prefix + name, f, overwrite=True)


def download(spec: Spec, client, folder: Path) -> Path:
    """Download the snapshot into folder; returns its path. SnapshotMissing without a marker."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    present = {b.name for b in client.list_blobs(name_starts_with=spec.prefix)}
    if spec.prefix + spec.marker not in present or spec.prefix + spec.file not in present:
        raise SnapshotMissing(f"no complete snapshot under {spec.prefix} in Blob Storage; run {spec.label}")
    for name in (spec.file, spec.marker):       # marker last, as in upload()
        with open(folder / name, "wb") as f:
            client.download_blob(spec.prefix + name).readinto(f)
    return folder / spec.file


def require_complete(spec: Spec, path: Path) -> None:
    """SnapshotMissing unless the snapshot at path has its marker next to it."""
    path = Path(path)
    if not path.exists() or not (path.parent / spec.marker).exists():
        raise SnapshotMissing(f"{path} is missing or incomplete (no {spec.marker})")


def count_records(spec: Spec, path: Path) -> int:
    """The record count the marker states."""
    return json.loads((Path(path).parent / spec.marker).read_text())["records"]


def read(spec: Spec, path: Path) -> Iterator[dict]:
    """The records of a snapshot file, streamed."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


# --- the GND's music persons (#136) ---------------------------------------------------

MUSIC_SUBJECT = "https://d-nb.info/standards/vocab/gnd/gnd-sc#14.4p"
MUSIC_OCCUPATIONS = (
    "Musiker", "Musikerin", "Komponist", "Komponistin", "Sänger", "Sängerin", "Opernsänger", "Opernsängerin",
    "Dirigent", "Dirigentin", "Pianist", "Pianistin", "Geiger", "Geigerin", "Violinist", "Violinistin", "Cellist",
    "Cellistin", "Organist", "Organistin", "Jazzmusiker", "Jazzmusikerin", "Songwriter", "Arrangeur",
    "Kapellmeister", "Liedermacher", "Schlagersänger", "Schlagersängerin", "Instrumentalist", "Instrumentalistin",
    "Chorleiter", "Bandleader", "Trompeter", "Klarinettist", "Saxophonist", "Gitarrist", "Gitarristin",
    "Kabarettist", "Kabarettistin", "Librettist", "Textdichter", "Liedtexter")
POOL = (f'(gndSubjectCategory.id:"{MUSIC_SUBJECT}" OR professionOrOccupation.label:('
        + " OR ".join(f'"{o}"' for o in MUSIC_OCCUPATIONS) + "))")


def reduce_person(record: dict) -> dict:
    """The fields of a lobid person record the name match needs (catalogue.gnd_by_name)."""
    return {
        "gnd": record.get("gndIdentifier"),
        "name": gnd_preferred_name(record),
        "variants": [v.strip() for v in record.get("variantName") or () if isinstance(v, str) and v.strip()],
        "birth": _first_date(record.get("dateOfBirth")),
        "death": _first_date(record.get("dateOfDeath")),
        "types": sorted(t for t in record.get("type") or () if t != "AuthorityResource"),
        "occupations": [o["label"] for o in record.get("professionOrOccupation") or () if o.get("label")],
    }


PERSONS = Spec(label="fetch-gnd-persons",
               url=_search_url(POOL, "type:Person", "jsonl"),
               count_url=_search_url(POOL, "type:Person", "json", size=0),
               prefix="persons/", file="gnd-music-persons.jsonl.gz", marker="gnd-music-persons.done.json",
               reduce=reduce_person)

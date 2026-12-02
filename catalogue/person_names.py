"""Display names of persons from the authority files.

A person with a GND ID takes the preferred name of the GND record (lobid.org),
else the German or English label of the Wikidata item. Only the public IDs are
sent. Each answer is cached as a file, so a re-run does not ask again. Standard
library only.

Usage: python -m catalogue.person_names <cache_dir>   (uses CATALOGUE_DATABASE_URL)
"""

import http.client
import json
import logging
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)
USER_AGENT = "eerc/0.1"
URLS = {"gnd": "https://lobid.org/gnd/{}.json",
        "wikidata": "https://www.wikidata.org/wiki/Special:EntityData/{}.json"}
MAX_RETRIES = 5
PAUSE = 0.25   # seconds between requests: at most 4 per second


def gnd_preferred_name(record: dict) -> str | None:
    name = record.get("preferredName")
    return name.strip() if isinstance(name, str) and name.strip() else None


def wikidata_label(entity: dict, qid: str) -> str | None:
    """Label from a Special:EntityData answer (or from the bare item)."""
    item = entity.get("entities", {}).get(qid, entity if "labels" in entity else {})
    labels = item.get("labels") or {}
    for lang in ("de", "en"):
        value = (labels.get(lang) or {}).get("value")
        if value and value.strip():
            return value.strip()
    return None


def _fetch_json(kind: str, ident: str) -> dict | None:
    """One record as JSON; None if the authority does not know the ID (404/410)."""
    if kind not in URLS:
        raise ValueError(f"kind must be one of {tuple(URLS)}")
    request = urllib.request.Request(URLS[kind].format(urllib.parse.quote(ident)),
                                     headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return None
            if e.code != 429 and e.code < 500:
                # Another client error would fail again at this ID: treat it as unknown.
                log.warning("%s %s: HTTP %s, treated as unknown", kind, ident, e.code)
                return None
            if attempt == MAX_RETRIES - 1:
                raise
            wait = e.headers.get("Retry-After")
            time.sleep(int(wait) if wait and wait.isdigit() else 5 * 2 ** attempt)
        except (TimeoutError, urllib.error.URLError, http.client.HTTPException, ConnectionError):
            if attempt == MAX_RETRIES - 1:
                raise
            time.sleep(5 * 2 ** attempt)
    raise RuntimeError("unreachable")


def _name(kind: str, ident: str, record: dict | None) -> str | None:
    if record is None:
        return None
    return gnd_preferred_name(record) if kind == "gnd" else wikidata_label(record, ident)


def fetch_names(ids: list[tuple[str, str]], cache_dir: Path, fetch=None,
                pause: float = PAUSE) -> dict[tuple[str, str], str]:
    """Name per ("gnd", id) / ("wikidata", qid); IDs without a name are left out.

    Every answer, also "unknown", is cached as {kind}-{id}.json in cache_dir.
    fetch(kind, id) returns the authority's record or None.
    """
    fetch = fetch or _fetch_json
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    names = {}
    for kind, ident in ids:
        path = cache_dir / f"{kind}-{urllib.parse.quote(ident, safe='')}.json"
        name, cached = None, False
        if path.exists():
            try:
                name, cached = json.loads(path.read_text(encoding="utf-8"))["name"], True
            except (ValueError, KeyError, TypeError):
                pass   # unreadable cache file (e.g. a run was killed): ask again
        if not cached:
            name = _name(kind, ident, fetch(kind, ident))
            # Write under another name and rename, so a killed run never leaves half a file.
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps({"name": name}), encoding="utf-8")
            os.replace(tmp, path)
            if pause:
                time.sleep(pause)
        if name:
            names[(kind, ident)] = name
    return names


def refresh_person_names(conn, cache_dir: Path, fetch=None, pause: float = PAUSE) -> int:
    """Set person.name from the authority file; return the number of rows changed."""
    persons = conn.execute("select id, name, gnd, wikidata from person"
                           " where gnd is not null or wikidata is not null order by id").fetchall()
    keys = {p["id"]: ("gnd", p["gnd"]) if p["gnd"] else ("wikidata", p["wikidata"]) for p in persons}
    names = fetch_names(sorted(set(keys.values())), cache_dir, fetch, pause)
    changed = 0
    for p in persons:
        name = names.get(keys[p["id"]])
        if name and name != p["name"]:
            conn.execute("update person set name = %s where id = %s", (name, p["id"]))
            changed += 1
    return changed


def main(cache_dir: Path) -> None:
    from catalogue.db import connect, pipeline_lock
    with connect() as conn, pipeline_lock(conn):
        print("person names changed:", refresh_person_names(conn, cache_dir))


if __name__ == "__main__":
    main(Path(sys.argv[1]))

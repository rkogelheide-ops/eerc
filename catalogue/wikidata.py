"""Wikidata batch lookup of authority IDs (data model design, section 9).

One SPARQL query per batch of IDs of one type returns every other ID and the
life dates of the matching items. Results are cached on disk, so a re-run
does not query again. Standard library only.

Usage: python -m catalogue.wikidata <cache_dir>   (uses CATALOGUE_DATABASE_URL)
"""

import hashlib
import http.client
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

from catalogue.persons import apply_authority_rows, normalise_isni

ENDPOINT = "https://query.wikidata.org/sparql"
USER_AGENT = "eerc/0.1"
PROPERTIES = {"gnd": "P227", "bnf": "P268", "isni": "P213", "viaf": "P214",
              "musicbrainz": "P434", "discogs": "P1953", "birth": "P569", "death": "P570"}
LOOKUP_TYPES = ("gnd", "bnf", "isni", "discogs")
SCALAR = ("gnd", "bnf", "viaf", "musicbrainz", "discogs")
MAX_RETRIES = 5


def _spaced_isni(value: str) -> str:
    v = normalise_isni(value)
    return " ".join(v[i:i + 4] for i in range(0, len(v), 4))


def build_query(id_type: str, ids: list[str]) -> str:
    if id_type not in LOOKUP_TYPES:
        raise ValueError(f"id_type must be one of {LOOKUP_TYPES}")
    # Wikidata stores ISNI without spaces today; older statements may still be spaced.
    values = ([v for i in ids for v in (normalise_isni(i), _spaced_isni(i))] if id_type == "isni"
              else list(ids))
    literals = " ".join(json.dumps(v) for v in values)
    optional = "\n".join(f"  OPTIONAL {{ ?item wdt:{p} ?{name} . }}" for name, p in PROPERTIES.items())
    return (f"SELECT ?item {' '.join('?' + n for n in PROPERTIES)} WHERE {{\n"
            f"  VALUES ?key {{ {literals} }}\n"
            f"  ?item wdt:{PROPERTIES[id_type]} ?key .\n{optional}\n}}")


def _date(value: str) -> str:
    v = value.lstrip("+")
    return v[:10] if len(v) >= 10 and v[4] == "-" else v[:4]


def parse_bindings(json_result: dict) -> tuple[list[dict], list[tuple[str, str]]]:
    """One row per item; IDs that occur on two items are dropped and reported."""
    items: dict[str, dict] = {}
    for binding in json_result.get("results", {}).get("bindings", []):
        qid = binding["item"]["value"].rsplit("/", 1)[-1]
        item = items.setdefault(qid, defaultdict(set))
        for name in PROPERTIES:
            if name in binding:
                value = binding[name]["value"]
                if name == "isni":
                    value = normalise_isni(value)
                elif name in ("birth", "death"):
                    value = _date(value)
                item[name].add(value)
    owners = defaultdict(set)
    for qid, item in items.items():
        for name in SCALAR + ("isni",):
            for value in item.get(name, ()):
                owners[(name, value)].add(qid)
    ambiguous = sorted(k for k, qids in owners.items() if len(qids) > 1)
    dropped = set(ambiguous)
    rows = []
    for qid, item in items.items():
        row = {"wikidata": qid}
        for name in SCALAR:
            values = sorted(v for v in item.get(name, ()) if (name, v) not in dropped)
            row[name] = values[0] if values else None
        row["isni"] = sorted(v for v in item.get("isni", ()) if ("isni", v) not in dropped)
        for name in ("birth", "death"):
            values = sorted(item.get(name, ()))
            row[name] = values[0] if values else None
        rows.append(row)
    return rows, ambiguous


def _fetch(query: str) -> dict:
    data = urllib.parse.urlencode({"query": query}).encode()
    request = urllib.request.Request(ENDPOINT, data=data, headers={
        "Accept": "application/sparql-results+json", "User-Agent": USER_AGENT})
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if (e.code != 429 and e.code < 500) or attempt == MAX_RETRIES - 1:
                raise
            wait = e.headers.get("Retry-After")
            time.sleep(int(wait) if wait and wait.isdigit() else 5 * 2 ** attempt)
        # Read timeout, connection reset, or an answer that breaks off midway
        # (http.client.IncompleteRead while json.load reads a chunked body).
        except (TimeoutError, urllib.error.URLError, http.client.HTTPException, ConnectionError):
            if attempt == MAX_RETRIES - 1:
                raise
            time.sleep(5 * 2 ** attempt)
    raise RuntimeError("unreachable")


def cached_batches(name: str, ids: list[str], build, cache_dir: Path, batch_size: int = 200,
                   fetch=None, pause: float = 1.0):
    """Yield the SPARQL result of build(batch) for every batch of ids.

    Each result is cached as {name}-{sha1 of the batch}.json in cache_dir and reused.
    """
    fetch = fetch or _fetch
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    for start in range(0, len(ids), batch_size):
        batch = ids[start:start + batch_size]
        path = cache_dir / f"{name}-{hashlib.sha1(chr(10).join(batch).encode()).hexdigest()}.json"
        if path.exists():
            result = json.loads(path.read_text(encoding="utf-8"))
        else:
            result = fetch(build(batch))
            path.write_text(json.dumps(result), encoding="utf-8")
            if pause and start + batch_size < len(ids):
                time.sleep(pause)
        yield result


def lookup(id_type: str, ids: list[str], cache_dir: Path, batch_size: int = 200, fetch=None,
           pause: float = 1.0, ambiguous: list | None = None) -> list[dict]:
    """Rows for all ids, batch by batch; each batch is cached and reused."""
    rows = []
    for result in cached_batches(id_type, ids, lambda batch: build_query(id_type, batch), cache_dir,
                                 batch_size, fetch, pause):
        batch_rows, batch_ambiguous = parse_bindings(result)
        rows += batch_rows
        if ambiguous is not None:
            ambiguous += batch_ambiguous
    return rows


def person_ids(conn) -> dict[str, list[str]]:
    return {
        "gnd": [r["v"] for r in conn.execute("select gnd v from person where gnd is not null order by 1")],
        "bnf": [r["v"] for r in conn.execute("select bnf v from person where bnf is not null order by 1")],
        "isni": [r["v"] for r in conn.execute("select distinct unnest(isni) v from person order by 1")],
        "discogs": [r["v"] for r in conn.execute("select discogs v from person where discogs is not null order by 1")],
    }


def main(cache_dir: Path) -> None:
    from catalogue.db import connect, pipeline_lock
    with connect() as conn, pipeline_lock(conn):
        for id_type, ids in person_ids(conn).items():
            ambiguous: list = []
            rows = lookup(id_type, ids, cache_dir / id_type, ambiguous=ambiguous)
            result = apply_authority_rows(conn, rows)
            print(id_type, len(ids), "ids,", len(rows), "items,", result)
            for name, value in ambiguous:
                print("  ambiguous:", name, value)


if __name__ == "__main__":
    main(Path(sys.argv[1]))

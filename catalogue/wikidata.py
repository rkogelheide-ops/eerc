"""Wikidata batch lookup of authority IDs (data model design, section 9).

One SPARQL query per batch of IDs of one type returns every other ID and the
life dates of the matching items. Results are cached on disk, so a re-run
does not query again. Standard library only.

Usage: python -m catalogue.wikidata <cache_dir>   (uses CATALOGUE_DATABASE_URL)
"""

import hashlib
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

from catalogue.authorities.clients import PROPERTIES, SCALAR, build_query, parse_items, sparql
from catalogue.persons import apply_authority_rows


def rows_from_items(items: list[dict]) -> tuple[list[dict], list[tuple[str, str]]]:
    """Rows for apply_authority_rows from items as parse_items gives them.

    Items with the same QID are merged. A value of an ID property (GND, BnF, VIAF,
    MusicBrainz, Discogs, ISNI) carried by two different items is dropped from both and
    reported as ambiguous: it cannot say which person it belongs to.
    """
    merged: dict[str, dict] = {}
    for item in items:
        target = merged.setdefault(item["wikidata"], defaultdict(set))
        for name in PROPERTIES:
            target[name].update(item.get(name, ()))
    owners = defaultdict(set)
    for qid, item in merged.items():
        for name in SCALAR + ("isni",):
            for value in item[name]:
                owners[(name, value)].add(qid)
    ambiguous = sorted(k for k, qids in owners.items() if len(qids) > 1)
    dropped = set(ambiguous)
    rows = []
    for qid, item in merged.items():
        row = {"wikidata": qid}
        for name in SCALAR:
            values = sorted(v for v in item[name] if (name, v) not in dropped)
            row[name] = values[0] if values else None
        row["isni"] = sorted(v for v in item["isni"] if ("isni", v) not in dropped)
        for name in ("birth", "death"):
            values = sorted(item[name])
            row[name] = values[0] if values else None
        rows.append(row)
    return rows, ambiguous


def parse_bindings(json_result: dict) -> tuple[list[dict], list[tuple[str, str]]]:
    """One row per item of one SPARQL answer; IDs that occur on two items are dropped and reported."""
    return rows_from_items(parse_items(json_result))


def cached_batches(name: str, ids: list[str], build, cache_dir: Path, batch_size: int = 200,
                   fetch=None, pause: float = 1.0):
    """Yield the SPARQL result of build(batch) for every batch of ids.

    Each result is cached as {name}-{sha1 of the batch}.json in cache_dir and reused.
    """
    fetch = fetch or sparql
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

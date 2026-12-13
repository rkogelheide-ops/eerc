"""Wikidata authority IDs and life dates for persons, from the authority store.

For the persons' GND, BnF, ISNI and Discogs IDs the store holds the Wikidata items
carrying them (fetched by catalogue.authorities.fetch). This step merges their other
IDs and life dates into person (data model design, section 9); it asks no service.
IDs not in the store yet are counted and reported: run the fetch step first.

Usage: python -m catalogue.wikidata [store_dir]   (uses CATALOGUE_DATABASE_URL;
  store_dir defaults to .cache/authorities, filled by `python -m catalogue.authorities pull`)
"""

import sys
from collections import defaultdict
from pathlib import Path

from catalogue.authorities.clients import PROPERTIES, SCALAR, parse_items
from catalogue.authorities.store import AuthorityStore
from catalogue.figures import refresh_figures
from catalogue.persons import apply_authority_rows, normalise_isni

DEFAULT_STORE = Path(".cache/authorities")
ITEM_KINDS = ("wikidata-by-gnd", "wikidata-by-bnf", "wikidata-by-isni", "wikidata-by-discogs", "wikidata-by-sbn")


def rows_from_items(items: list[dict]) -> tuple[list[dict], list[tuple[str, str]]]:
    """Rows for apply_authority_rows from items as parse_items gives them.

    Items with the same QID are merged. A value of an ID property (GND, BnF, VIAF,
    MusicBrainz, Discogs, SBN, ISNI) carried by two different items is dropped from both and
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
        row, also = {"wikidata": qid}, {}
        for name in SCALAR:
            values = sorted(v for v in item[name] if (name, v) not in dropped)
            row[name] = values[0] if values else None
            if name == "sbn" and len(values) > 1:
                # SBN keeps duplicate authorities that Wikidata lists under one item: the
                # further IDs are matched too (persons._matching), never stored.
                also[name] = values[1:]
        if also:
            row["also"] = also
        row["isni"] = sorted(v for v in item["isni"] if ("isni", v) not in dropped)
        for name in ("birth", "death"):
            values = sorted(item[name])
            row[name] = values[0] if values else None
        rows.append(row)
    return rows, ambiguous


def parse_bindings(json_result: dict) -> tuple[list[dict], list[tuple[str, str]]]:
    """One row per item of one SPARQL answer; IDs that occur on two items are dropped and reported."""
    return rows_from_items(parse_items(json_result))


def person_ids(conn) -> dict[str, list[str]]:
    return {
        "gnd": [r["v"] for r in conn.execute("select gnd v from person where gnd is not null order by 1")],
        "bnf": [r["v"] for r in conn.execute("select bnf v from person where bnf is not null order by 1")],
        "isni": [r["v"] for r in conn.execute("select distinct unnest(isni) v from person order by 1")],
        "discogs": [r["v"] for r in conn.execute("select discogs v from person where discogs is not null order by 1")],
        "sbn": [r["v"] for r in conn.execute("select sbn v from person where sbn is not null order by 1")],
    }


def apply_from_store(conn, store: AuthorityStore) -> dict:
    """Merge the stored Wikidata items of all persons' IDs into person, in one go.

    Returns the rows applied, the IDs missing from the store per type, the ambiguous
    values, and what apply_authority_rows did. Ambiguity is decided over all items read
    here (rows_from_items), so it does not depend on how IDs fell into SPARQL batches.
    """
    items, missing = [], {}
    for id_type, ids in person_ids(conn).items():
        kind = f"wikidata-by-{id_type}"
        missing[id_type] = 0
        for ident in dict.fromkeys(normalise_isni(i) if id_type == "isni" else i for i in ids):
            value, present = store.get(kind, ident)
            if present:
                items += value
            else:
                missing[id_type] += 1
    rows, ambiguous = rows_from_items(items)
    result = apply_authority_rows(conn, rows)
    return {"rows": len(rows), "missing": missing, "ambiguous": ambiguous, **result}


def open_store(store_dir: Path, kinds: tuple[str, ...]) -> AuthorityStore:
    """The store in store_dir; stops when it is empty or holds none of the kinds the caller
    reads (e.g. after a fetch of other steps only): nobody would find anything."""
    store = AuthorityStore(store_dir)
    hint = "run `python -m catalogue.authorities pull` or the fetch-authorities job"
    if store.is_empty():
        raise SystemExit(f"authority store {store_dir} is empty: {hint}")
    if not any(store.entries(kind) for kind in kinds):
        raise SystemExit(f"authority store {store_dir} has no {' or '.join(kinds)}: {hint}")
    return store


def main(store_dir: Path = DEFAULT_STORE) -> None:
    from catalogue.db import connect, pipeline_lock
    store = open_store(store_dir, ITEM_KINDS)
    with connect() as conn, pipeline_lock(conn):
        result = apply_from_store(conn, store)
        print(f"wikidata: {result['rows']} items applied, {result['updated']} persons updated, "
              f"{result['merged']} merged, {result['conflicts']} conflicts")
        not_in_store = {k: v for k, v in result["missing"].items() if v}
        if not_in_store:
            print("  not in the authority store yet (run fetch-authorities):", not_in_store)
        for name, value in result["ambiguous"]:
            print("  ambiguous:", name, value)
        refresh_figures(conn)   # merged persons: the search counts credits per person from the snapshot


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_STORE)

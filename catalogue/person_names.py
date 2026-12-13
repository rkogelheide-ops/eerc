"""Display names of persons from the DNB records and the authority store.

A person with a GND ID takes the preferred name of the GND record, else the
German or English label of the Wikidata item. The names come, in this order:

1. GND names from our own DNB records (source_record payloads, MARC person
   fields 100/600/700 with a "(DE-588)" $0);
2. the GND names lobid gave, from the authority store (gnd-names);
3. Wikidata labels for persons without a GND name, from the store (wikidata-labels).

No service is asked here: catalogue.authorities.fetch fills the store. IDs the store
does not hold yet are counted ("not_in_store") and picked up after the next fetch.

Usage: python -m catalogue.person_names [store_dir]   (uses CATALOGUE_DATABASE_URL;
  store_dir defaults to .cache/authorities, filled by `python -m catalogue.authorities pull`)
  At the end the name links are evaluated again (catalogue.name_linking): it compares
  credits with person.name, and its decisions depend on the GND and Wikidata IDs the
  wikidata job adds. Run order: fetch-authorities, wikidata, then person-names.
"""

import logging
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from catalogue.authorities.store import AuthorityStore
from catalogue.figures import refresh_figures
from catalogue.name_linking import link_by_name
from catalogue.wikidata import DEFAULT_STORE, open_store

log = logging.getLogger(__name__)

# The DNB records hold decomposed letters (e + U+0301), lobid composed ones (NFC).
# The DNB marks the part of a name that is not sorted on (e.g. "von") with
# U+0098 ... U+009C; the GND preferred name has the plain text.
NON_SORTING = str.maketrans("", "", "\u0098\u009c")

# Person fields with a GND $0 and their name subfields, counted per spelling.
# Extracted in the database, so only a few thousand rows travel.
DNB_PERSON_FIELDS = """
select g.gnd, x.subfields, count(*) n
from source_record r
cross join lateral jsonb_array_elements(r.payload -> 'df') f
cross join lateral (select substr(s ->> 1, 9) gnd from jsonb_array_elements(f -> 3) s
                    where s ->> 0 = '0' and s ->> 1 like '(DE-588)%' limit 1) g
cross join lateral (select coalesce(jsonb_agg(s order by i) filter (where s ->> 0 in ('a', 'b', 'c')), '[]') subfields
                    from jsonb_array_elements(f -> 3) with ordinality t(s, i)) x
where r.source_id = (select id from source where code = 'dnb') and r.withdrawn_at is null
  and f ->> 0 in ('100', '600', '700')
group by 1, 2
"""


# --- GND names from the DNB records ------------------------------------------

def marc_person_name(subfields: list) -> str | None:
    """The GND preferred name from a MARC person field: $a, then " $b", then ", $c" for each $c.

    lobid writes "Friedrich II., Preußen, König" for $a Friedrich $b II. $c Preußen, König.
    """
    parts = {"a": [], "b": [], "c": []}
    for code, value in subfields:
        value = unicodedata.normalize("NFC", " ".join(value.translate(NON_SORTING).split()))
        if code in parts and value:
            parts[code].append(value)
    if not parts["a"]:
        return None
    name = " ".join(parts["a"] + parts["b"])
    return ", ".join([name] + parts["c"])


def gnd_names_from_fields(rows) -> dict[str, str]:
    """gnd -> name from (gnd, subfields, count) rows; the spelling used most often wins."""
    counts: dict[str, Counter] = defaultdict(Counter)
    for gnd, subfields, n in rows:
        name = marc_person_name(subfields)
        if name:
            counts[gnd][name] += n
    # Most frequent first; on a tie the alphabetically first, so a re-run gives the same name.
    return {gnd: min(c.items(), key=lambda kv: (-kv[1], kv[0]))[0] for gnd, c in counts.items()}


def dnb_gnd_names(conn) -> dict[str, str]:
    rows = conn.execute(DNB_PERSON_FIELDS).fetchall()
    return gnd_names_from_fields((r["gnd"], r["subfields"], r["n"]) for r in rows)


# --- Refresh -----------------------------------------------------------------

def refresh_person_names(conn, store: AuthorityStore, stats: dict | None = None) -> int:
    """Set person.name and person.name_source ('gnd' or 'wikidata') from the DNB records
    and the authority store; return the number of names changed. name_source is also set
    where the name already was the authority's, so the website knows which names are GND
    names. stats, if given, receives the counts.
    """
    persons = conn.execute("select id, name, name_source, gnd, wikidata from person"
                           " where gnd is not null or wikidata is not null order by id").fetchall()
    from_dnb = dnb_gnd_names(conn)

    counts = Counter({"dnb": 0, "lobid": 0, "wikidata": 0, "none": 0, "changed": 0, "unchanged": 0,
                      "not_in_store": 0})
    missing: set[tuple[str, str]] = set()
    updates = []
    for p in persons:
        name = None
        if p["gnd"] in from_dnb:
            name, origin, source = from_dnb[p["gnd"]], "dnb", "gnd"
        elif p["gnd"]:
            stored, present = store.get("gnd-names", p["gnd"])
            if not present:
                missing.add(("gnd", p["gnd"]))
            elif stored:
                name, origin, source = stored, "lobid", "gnd"
        if name is None and p["wikidata"]:
            label, present = store.get("wikidata-labels", p["wikidata"])
            if not present:
                missing.add(("wikidata", p["wikidata"]))
            elif label:
                name, origin, source = label, "wikidata", "wikidata"
        if name is None:
            counts["none"] += 1
            continue
        counts[origin] += 1
        counts["unchanged" if name == p["name"] else "changed"] += 1
        if (name, source) != (p["name"], p["name_source"]):
            updates.append((name, source, p["id"]))
    counts["not_in_store"] = len(missing)
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany("update person set name = %s, name_source = %s where id = %s", updates)
    if stats is not None:
        stats.update(counts)
    return counts["changed"]


def main(store_dir: Path = DEFAULT_STORE) -> None:
    from catalogue.db import connect, pipeline_lock
    store = open_store(store_dir, ("gnd-names", "wikidata-labels"))
    started = time.monotonic()
    stats: dict = {}
    with connect() as conn, pipeline_lock(conn):
        refresh_person_names(conn, store, stats=stats)
        print(f"person names: {stats['dnb']} from DNB records, {stats['lobid']} from lobid, "
              f"{stats['wikidata']} from Wikidata, {stats['none']} without a name; "
              f"{stats['changed']} changed, {stats['unchanged']} unchanged; "
              f"{stats['not_in_store']} IDs not in the authority store yet "
              f"({time.monotonic() - started:.0f} s)")
        # Always, not only when a name changed: person.name is one of the variants
        # link_by_name compares credits with, and the wikidata job (run before this one)
        # changes which persons have an ID, which the decisions depend on (V2).
        step = time.monotonic()
        print("linked by name:", link_by_name(conn), f"({time.monotonic() - step:.0f} s)")
        refresh_figures(conn)   # the search counts credits per person from the snapshot


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_STORE)

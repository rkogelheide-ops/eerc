"""What a person row stands for: a person, an ensemble or a placeholder (#64, #162,
docs/superpowers/specs/2026-12-22-person-kinds-design.md).

The rule, in this order:
1. placeholder: an authority ID of the row is listed in catalogue/data/placeholder_persons.csv
   ("unbekannter Urheber", "verschiedene Interpreten", "überliefert", ...);
2. ensemble: the row's GND record (the authority store's gnd-profiles) has type CorporateBody
   (#287; orchestras, groups, bands, but also firms and institutions; a Family stays a person);
3. person: the row has a birth or death date (a band named after its leader with Wikidata
   life dates stays a person);
4. ensemble: the name is an ensemble name (catalogue.name_linking.is_pseudo: orchestra, chor,
   band, quartet, ...), or at least 3 credits of which more than half have role category
   'ensemble' (all mention_person rows of the person; a row without category counts toward
   the total only);
5. person otherwise.

The build sets person.kind in stage B2 (rebuild/stage_b_persons.set_kinds).

Usage: python -m catalogue.person_kinds report OUT_DIR [--store DIR]   (uses CATALOGUE_DATABASE_URL)
  writes ensembles.csv, kept_persons.csv, placeholders.csv, sample.csv and top.csv; read-only.
"""

import argparse
import csv
import random
from collections.abc import Iterable
from pathlib import Path

from catalogue.name_linking import is_pseudo

KINDS = ("person", "ensemble", "placeholder")
MIN_ROLE_CREDITS = 3
ID_KINDS = ("gnd", "wikidata", "bnf", "discogs", "sbn", "viaf", "musicbrainz")
KIND_COLUMNS = ("id", "name", "birth_text", "death_text") + ID_KINDS
ENSEMBLE_GND_TYPES = frozenset({"CorporateBody"})
PLACEHOLDERS_CSV = Path(__file__).parent / "data" / "placeholder_persons.csv"
ROLE_COUNTS_SQL = ("select person_id, count(*) n, count(*) filter (where role_category = 'ensemble') e"
                   " from mention_person where person_id is not null group by 1")


def load_placeholders(path: Path = PLACEHOLDERS_CSV) -> set[str]:
    with open(path, encoding="utf-8", newline="") as f:
        return {row["id"].strip() for row in csv.DictReader(f) if (row.get("id") or "").strip()}


def gnd_types(store, person: dict) -> tuple[str, ...]:
    """The GND types of the row's GND ID from the store's gnd-profiles; () without store, ID or profile."""
    if store is None or not person.get("gnd"):
        return ()
    profile, _present = store.get("gnd-profiles", person["gnd"])
    return tuple((profile or {}).get("types") or ())


def decide_kind(person: dict, credits: int, ensemble_credits: int, placeholders: set[str],
                gnd_types: Iterable[str] = ()) -> tuple[str, str]:
    """(kind, reason); reason: placeholder, gnd_type, life_dates, name, roles, name+roles or person."""
    if any(person.get(k) and f"{k}:{person[k]}" in placeholders for k in ID_KINDS):
        return "placeholder", "placeholder"
    if ENSEMBLE_GND_TYPES.intersection(gnd_types):
        return "ensemble", "gnd_type"
    by_name = is_pseudo(person["name"] or "")
    by_roles = credits >= MIN_ROLE_CREDITS and 2 * ensemble_credits > credits
    if not (by_name or by_roles):
        return "person", "person"
    if person.get("birth_text") or person.get("death_text"):
        return "person", "life_dates"
    return "ensemble", "name+roles" if by_name and by_roles else "name" if by_name else "roles"


REPORT_COLUMNS = ("id", "name", "ids", "credits", "ensemble_share", "reason")
TOP = 50


def _report_row(person: dict, credits: int, ensemble_credits: int, reason: str) -> dict:
    return {"id": person["id"], "name": person["name"],
            "ids": "; ".join(f"{k}:{person[k]}" for k in ID_KINDS if person.get(k)),
            "credits": credits, "ensemble_share": f"{ensemble_credits / credits:.2f}" if credits else "",
            "reason": reason}


def write_report(conn, out: Path, sample: int = 50, min_roles: int = 15, seed: int = 64,
                 store=None) -> dict[str, int]:
    """Write the owner's check of the kind rule (read-only): ensembles.csv, kept_persons.csv
    (life dates keep them persons), placeholders.csv, sample.csv (`sample` random ensembles,
    at least `min_roles` of them matched by roles only, if there are that many) and top.csv
    (the TOP ensembles with the most credits). store: the authority store whose gnd-profiles
    give the GND types, as in the build; None decides without them. Returns the rows per file."""
    placeholders = load_placeholders()
    roles = {r["person_id"]: (r["n"], r["e"]) for r in conn.execute(ROLE_COUNTS_SQL)}
    files: dict[str, list[dict]] = {"ensembles": [], "kept_persons": [], "placeholders": []}
    for person in conn.execute(f"select {', '.join(KIND_COLUMNS)} from person order by id"):
        n, e = roles.get(person["id"], (0, 0))
        kind, reason = decide_kind(person, n, e, placeholders, gnd_types(store, person))
        target = {"ensemble": "ensembles", "placeholder": "placeholders"}.get(
            kind, "kept_persons" if reason == "life_dates" else None)
        if target:
            files[target].append(_report_row(person, n, e, reason))
    ensembles = files["ensembles"]
    rnd = random.Random(seed)
    by_roles = [r for r in ensembles if r["reason"] == "roles"]
    first = rnd.sample(by_roles, min(min_roles, len(by_roles)))
    rest = [r for r in ensembles if r not in first]
    files["sample"] = first + rnd.sample(rest, min(sample - len(first), len(rest)))
    files["top"] = sorted(ensembles, key=lambda r: (-r["credits"], r["id"]))[:TOP]
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in files.items():
        with open(out / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=REPORT_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
    return {name: len(rows) for name, rows in files.items()}


def main(argv: list[str] | None = None) -> None:
    from catalogue.db import connect
    from catalogue.wikidata import DEFAULT_STORE, open_store
    parser = argparse.ArgumentParser(prog="python -m catalogue.person_kinds")
    sub = parser.add_subparsers(dest="command", required=True)
    report = sub.add_parser("report", help="write ensembles.csv, kept_persons.csv, placeholders.csv,"
                                           " sample.csv and top.csv (read-only)")
    report.add_argument("out", type=Path)
    report.add_argument("--store", type=Path, default=DEFAULT_STORE)
    args = parser.parse_args(argv)
    store = open_store(args.store, ("gnd-profiles",))
    with connect() as conn:
        conn.execute("set statement_timeout = '300s'")
        print(write_report(conn, args.out, store=store))


if __name__ == "__main__":
    main()

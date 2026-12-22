"""Persons without GND or Wikidata matched to the GND by name (#136,
docs/superpowers/specs/2026-12-22-gnd-by-name-design.md).

The candidates are the GND's music persons of the persons snapshot (catalogue.gnd_snapshots,
job fetch-gnd-persons); no service is asked here. The rule:

- our name gives a key "surname,given names" (a Discogs suffix " (2)" dropped; without a comma
  the last word is the surname). No key for one word, for given names that are only
  initials, and for credits naming several persons ("Collins And Harlan", "Hammerstein - Kern",
  more than one comma). GND names give the key of their first two comma parts; preferred
  names and variants both count. Keys are case-folded, without diacritics and periods;
- with y0 the earliest year of the person's credits, a candidate fits when it has a birth
  year, was at least 15 at y0 and, for a person with a performing credit, was not dead
  before y0 - 1;
- a link needs exactly one fitting candidate, while every other candidate is too young; an
  undated namesake or one ruled out only by its death blocks the link (when in doubt, no link).
  Pairs listed in catalogue/data/gnd_by_name_exceptions.csv are never linked.

Build stage B2 applies it (rebuild/stage_b_persons.link_gnd_by_name).

Usage: python -m catalogue.gnd_by_name report OUT_DIR --snapshot FILE   (uses CATALOGUE_DATABASE_URL)
  writes links.csv (every link, with the row it would merge with), several.csv (several fitting
  or blocking candidates) and sample.csv (the owner's review set: the links with the most
  credits plus random ones); read-only.
"""

import csv
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

EXCEPTIONS_CSV = Path(__file__).parent / "data" / "gnd_by_name_exceptions.csv"
MIN_AGE = 15
DISCOGS_SUFFIX = re.compile(r"\s*\(\d+\)$")
COMPOSITE = re.compile(r"\s(?:and|und)\s|\s&\s|\s-\s|\s/\s", re.IGNORECASE)


def normalise(text: str) -> str:
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    text = re.sub(r"\s+", " ", text.casefold().replace(".", " ")).strip()
    return re.sub(r"\s*,\s*", ",", text)


def our_key(name: str) -> tuple[str | None, str | None]:
    """(key, None), or (None, reason) with reason one_word, initials or composite."""
    n = DISCOGS_SUFFIX.sub("", name or "").strip()
    if COMPOSITE.search(n) or n.count(",") > 1:
        return None, "composite"
    if "," in n:
        surname, given = (part.strip() for part in n.split(",", 1))
    else:
        words = n.split()
        surname, given = (words[-1], " ".join(words[:-1])) if words else ("", "")
    if not surname or not given:
        return None, "one_word"
    if all(len(w) == 1 for w in given.replace(".", " ").split()):
        return None, "initials"
    return normalise(f"{surname}, {given}"), None


def gnd_key(name: str) -> str | None:
    parts = (name or "").split(",")
    if len(parts) < 2 or not parts[0].strip() or not parts[1].strip():
        return None
    return normalise(f"{parts[0]},{parts[1]}")


def index_candidates(records: Iterable[dict]) -> dict[str, list[dict]]:
    """key -> the snapshot records carrying it as preferred name or variant (each once). A GND
    ID the stream delivered twice counts once (the first); records without a GND ID are skipped."""
    index: dict[str, list[dict]] = defaultdict(list)
    seen: set[str] = set()
    for record in records:
        if not record.get("gnd") or record["gnd"] in seen:
            continue
        seen.add(record["gnd"])
        for key in {gnd_key(n) for n in [record.get("name") or ""] + list(record.get("variants") or ())} - {None}:
            index[key].append(record)
    return dict(index)


def _year(value: str | None) -> int | None:
    return int(value[:4]) if value and value[:4].isdigit() else None


def fit(candidate: dict, y0: int, performing: bool) -> str:
    """fits, no_dates, too_young or dead."""
    birth, death = _year(candidate.get("birth")), _year(candidate.get("death"))
    if birth is None:
        return "no_dates"
    if birth + MIN_AGE > y0:
        return "too_young"
    if performing and death is not None and death < y0 - 1:
        return "dead"
    return "fits"


@dataclass
class Decision:
    outcome: str
    gnd: str | None = None
    candidate: dict | None = None
    candidates: list[tuple[dict, str]] = field(default_factory=list)   # (candidate, fit)


OUTCOMES = ("linked", "several", "blocked", "no_dates", "dates_misfit", "no_candidate", "no_years",
            "one_word", "initials", "composite", "exception")


def decide(name: str, y0: int | None, performing: bool, index: dict, exceptions: set[tuple[str, str]] = frozenset(),
           person_ids: Iterable[str] = ()) -> Decision:
    """The outcome for one person: linked (with gnd and candidate) or why not (OUTCOMES)."""
    key, reason = our_key(name)
    if reason:
        return Decision(reason)
    if y0 is None:
        return Decision("no_years")
    candidates = index.get(key, [])
    if not candidates:
        return Decision("no_candidate")
    verdicts = [(c, fit(c, y0, performing)) for c in candidates]
    fitting = [c for c, v in verdicts if v == "fits"]
    if len(fitting) > 1:
        return Decision("several", candidates=verdicts)
    if len(fitting) == 1:
        if any(v in ("no_dates", "dead") for _, v in verdicts):
            return Decision("blocked", candidates=verdicts)
        gnd = fitting[0]["gnd"]
        if any((pid, gnd) in exceptions for pid in person_ids):
            return Decision("exception", candidates=verdicts)
        return Decision("linked", gnd, fitting[0], verdicts)
    if any(v == "no_dates" for _, v in verdicts):
        return Decision("no_dates", candidates=verdicts)
    return Decision("dates_misfit", candidates=verdicts)


def load_exceptions(path: Path = EXCEPTIONS_CSV) -> set[tuple[str, str]]:
    """(person, gnd) pairs the owner rejected; person as discogs:<id>, bnf:<id> or sbn:<id>."""
    with open(path, encoding="utf-8", newline="") as f:
        return {(r["person"].strip(), r["gnd"].strip()) for r in csv.DictReader(f)
                if (r.get("person") or "").strip() and (r.get("gnd") or "").strip()}


# --- facts of our persons, shared by build stage B2 and the report -----------------------

def person_facts(conn, ids: list[int]) -> dict[int, dict]:
    """person id -> y0 (earliest credit year), y1, performing (any performing credit), n (credits), roles."""
    from catalogue.roles import PERFORMING
    return {r["person_id"]: r for r in conn.execute(
        "select mp.person_id, min(m.year_from) y0, max(m.year_from) y1,"
        " bool_or(mp.role_category = any(%s)) performing, count(*) n,"
        " string_agg(distinct mp.role_category, ',' order by mp.role_category) roles"
        " from mention_person mp join mention m on m.id = mp.mention_id where mp.person_id = any(%s) group by 1",
        (list(PERFORMING), list(ids)))}


NO_FACTS = {"y0": None, "y1": None, "performing": False, "n": 0, "roles": None}
MERGE_ID_KINDS = ("discogs", "bnf", "sbn")


def person_ids(row: dict) -> list[str]:
    """The IDs an exception names a person by: discogs:<id>, bnf:<id>, sbn:<id>."""
    return [f"{k}:{row[k]}" for k in MERGE_ID_KINDS if row.get(k)]


# --- the owner's report -------------------------------------------------------------------

LINK_COLUMNS = ("person_id", "name", "discogs", "credits", "first_year", "last_year", "roles", "gnd", "gnd_name",
                "birth", "death", "occupations", "merge_with_id", "merge_with_name", "merge_with_discogs")
SEVERAL_COLUMNS = ("person_id", "name", "discogs", "credits", "first_year", "outcome", "candidates")


def _candidate_text(candidate: dict, verdict: str) -> str:
    return f"{candidate['gnd']} {candidate.get('name')} {candidate.get('birth') or ''}–{candidate.get('death') or ''} {verdict}"


def write_report(conn, snapshot: Path, out: Path, sample: int = 50, seed: int = 136) -> dict[str, int]:
    """Write links.csv, several.csv and sample.csv for the live persons (read-only). The kind is
    decided here (catalogue.person_kinds), not read from person.kind, which may predate #64.
    Returns the rows per file and the counts per outcome."""
    import random

    from catalogue import gnd_snapshots
    from catalogue.person_kinds import KIND_COLUMNS, ROLE_COUNTS_SQL, decide_kind, load_placeholders

    gnd_snapshots.require_complete(gnd_snapshots.PERSONS, snapshot)
    index = index_candidates(gnd_snapshots.read(gnd_snapshots.PERSONS, snapshot))
    exceptions = load_exceptions()
    placeholders = load_placeholders()
    roles = {r["person_id"]: (r["n"], r["e"]) for r in conn.execute(ROLE_COUNTS_SQL)}
    credits = {r["person_id"]: r["public_credits"] for r in conn.execute("select * from person_figures")}
    holders, rows = {}, []
    for p in conn.execute(f"select {', '.join(KIND_COLUMNS)} from person order by id"):
        if p["gnd"]:
            holders[p["gnd"]] = p
        elif not p["wikidata"] and decide_kind(p, *roles.get(p["id"], (0, 0)), placeholders)[0] == "person":
            rows.append(p)
    facts = person_facts(conn, [p["id"] for p in rows])
    counts = dict.fromkeys((f"gnd_by_name_{o}" for o in OUTCOMES), 0)
    links, several = [], []
    for p in rows:
        f = facts.get(p["id"]) or NO_FACTS
        d = decide(p["name"], f["y0"], bool(f["performing"]), index, exceptions, person_ids(p))
        counts[f"gnd_by_name_{d.outcome}"] += 1
        base = {"person_id": p["id"], "name": p["name"], "discogs": p["discogs"], "credits": credits.get(p["id"], 0)}
        if d.outcome == "linked":
            c = d.candidate
            links.append(base | {"first_year": f["y0"], "last_year": f["y1"], "roles": f["roles"], "gnd": d.gnd,
                                 "gnd_name": c.get("name"), "birth": c.get("birth"), "death": c.get("death"),
                                 "occupations": "; ".join(c.get("occupations") or [])})
        elif d.outcome in ("several", "blocked"):
            several.append(base | {"first_year": f["y0"], "outcome": d.outcome,
                                   "candidates": " | ".join(_candidate_text(c, v) for c, v in d.candidates)})
    # As the build (rebuild/stage_b_persons.link_gnd_by_name): links in order of all their credits,
    # an existing holder is kept, else the first link of a GND.
    links.sort(key=lambda r: (-(facts.get(r["person_id"]) or NO_FACTS)["n"], r["person_id"]))
    first_of: dict[str, dict] = {}
    for link in links:
        target = holders.get(link["gnd"]) or first_of.get(link["gnd"])
        if target is None:
            first_of[link["gnd"]] = {"id": link["person_id"], "name": link["name"], "discogs": link["discogs"]}
        else:
            link |= {"merge_with_id": target["id"], "merge_with_name": target["name"],
                     "merge_with_discogs": target["discogs"]}
    rest = links[sample:]
    chosen = links[:sample] + random.Random(seed).sample(rest, min(sample, len(rest)))
    out.mkdir(parents=True, exist_ok=True)
    for name, columns, data in (("links", LINK_COLUMNS, links), ("several", SEVERAL_COLUMNS, several),
                                ("sample", LINK_COLUMNS, chosen)):
        with open(out / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            writer.writerows(data)
    return {"links": len(links), "several": len(several), "sample": len(chosen), **counts}


def main(argv: list[str] | None = None) -> None:
    import argparse

    from catalogue.db import connect
    parser = argparse.ArgumentParser(prog="python -m catalogue.gnd_by_name")
    sub = parser.add_subparsers(dest="command", required=True)
    report = sub.add_parser("report", help="write links.csv, several.csv and sample.csv (read-only)")
    report.add_argument("out", type=Path)
    report.add_argument("--snapshot", type=Path, required=True, help="GND music persons snapshot file")
    args = parser.parse_args(argv)
    with connect() as conn:
        conn.execute("set statement_timeout = '300s'")
        print(write_report(conn, args.snapshot, args.out))


if __name__ == "__main__":
    main()

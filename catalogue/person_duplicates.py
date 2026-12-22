"""Person duplicates merged by name (#62, docs/superpowers/specs/2026-12-22-person-duplicates-design.md).

A person without an authority name (no GND or Wikidata name; a GND ID that gave no name counts
as none) merges into the one person whose name comes from the GND or Wikidata and has the same
name key, unless something speaks against it: several such persons with the key, a different ID
of the same kind on the anchor or among the candidates of the key, a first credit before the
anchor was ten years old, or a line in catalogue/data/person_merge_exceptions.csv.

The build applies the merges in stage B2 (rebuild/stage_b_persons.merge_duplicates).

Usage: python -m catalogue.person_duplicates report OUT_DIR   (uses CATALOGUE_DATABASE_URL)
  writes merges.csv, blocked.csv and sample.csv for the owner's check; read-only.
"""

import csv
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from catalogue.name_linking import _readable, is_pseudo, name_key

BLOCK_KINDS = ("discogs", "bnf", "sbn", "viaf", "musicbrainz")
EXCEPTION_KINDS = ("gnd", "wikidata") + BLOCK_KINDS
MIN_AGE = 10
EXCEPTIONS_CSV = Path(__file__).parent / "data" / "person_merge_exceptions.csv"
PERSON_COLUMNS = ("id", "name", "name_source", "gnd", "wikidata") + BLOCK_KINDS + ("birth_text",)

_NUMBERED = re.compile(r"\(\d+\)\s*$")
_YEAR = re.compile(r"^-?\d{3,4}")


@dataclass(frozen=True)
class Decision:
    drop: int
    keep: int
    outcome: str   # merge, anchor_conflict, candidate_conflict, several_anchors, life_dates, exception


def load_exceptions(path: Path = EXCEPTIONS_CSV) -> set[tuple[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return {(row["drop"].strip(), row["keep"].strip()) for row in csv.DictReader(f)}


def birth_year(text: str | None) -> int | None:
    m = _YEAR.match(text or "")
    return int(m.group()) if m else None


def _full_key(name: str):
    key = name_key(name)
    return key if key.surname and key.given else None


def _is_candidate(person: dict) -> bool:
    name = person["name"] or ""
    return (person["name_source"] is None and person["wikidata"] is None
            and not _NUMBERED.search(name) and _readable(name, inverted=True) and not is_pseudo(name))


def _clash(a: dict, b: dict) -> bool:
    return any(a[k] and b[k] and a[k] != b[k] for k in BLOCK_KINDS)


def _excepted(drop: dict, keep: dict, exceptions: set[tuple[str, str]]) -> bool:
    drops = {f"{k}:{drop[k]}" for k in EXCEPTION_KINDS if drop.get(k)}
    keeps = {f"{k}:{keep[k]}" for k in EXCEPTION_KINDS if keep.get(k)}
    return any(d in drops and k in keeps for d, k in exceptions)


def find_duplicates(persons: list[dict], first_years: Callable[[list[int]], dict[int, int]],
                    exceptions: set[tuple[str, str]]) -> list[Decision]:
    """One decision per candidate whose name key matches an anchor, sorted by (keep, drop)."""
    anchors: dict = defaultdict(list)
    for person in persons:
        if person["name_source"] in ("gnd", "wikidata") and (key := _full_key(person["name"] or "")):
            anchors[key].append(person)
    candidates: dict = defaultdict(list)
    for person in persons:
        if _is_candidate(person) and (key := _full_key(person["name"])) and key in anchors:
            candidates[key].append(person)

    decisions: list[Decision] = []
    pending: list[tuple[dict, dict]] = []
    for key, drops in candidates.items():
        found = sorted(anchors[key], key=lambda a: a["id"])
        keep = found[0]
        if len(found) > 1:
            decisions += [Decision(d["id"], keep["id"], "several_anchors") for d in drops]
            continue
        rest = []
        for d in drops:
            if _clash(d, keep):
                decisions.append(Decision(d["id"], keep["id"], "anchor_conflict"))
            else:
                rest.append(d)
        if any(len({d[k] for d in rest if d[k]}) > 1 for k in BLOCK_KINDS):
            decisions += [Decision(d["id"], keep["id"], "candidate_conflict") for d in rest]
            continue
        pending += [(d, keep) for d in rest]

    first = first_years([d["id"] for d, _ in pending]) if pending else {}
    for drop, keep in pending:
        born, year = birth_year(keep["birth_text"]), first.get(drop["id"])
        if born is not None and year is not None and year < born + MIN_AGE:
            outcome = "life_dates"
        elif _excepted(drop, keep, exceptions):
            outcome = "exception"
        else:
            outcome = "merge"
        decisions.append(Decision(drop["id"], keep["id"], outcome))
    return sorted(decisions, key=lambda d: (d.keep, d.drop))

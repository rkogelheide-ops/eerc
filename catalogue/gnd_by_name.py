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
    """key -> the snapshot records carrying it as preferred name or variant (each once)."""
    index: dict[str, list[dict]] = defaultdict(list)
    for record in records:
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

"""Link an open library author credit through the title of its side (issue #380, build step B2b).

Spec: docs/superpowers/specs/2026-12-31-title-person-linking-380.md (approved by the owner 2026-12-31).

The DNB writes "Gilbert" without an ID, and several Gilberts wrote hits. The other sources often credit
the same title with an ID. An open credit links to person P when, among the authority credits of the
other sources for the same title and surname, at least MIN_CREDITS remain and P holds at least SHARE.

- Titles are compared by main title and translations. Generic titles ("Ave Maria", "Allegro") do not
  count, and a credit whose title covers several sides stays open.
- Evidence are persons of kind `person`, without entries known by a surname alone that have no GND or
  Wikidata ID.
- Namesake guard: no link when a second identified person with the surname is credited for the title.
- A given name in the credit must fit the person, also their main name if that has the same surname.
- A surname alone, an initial or an abbreviation needs a P with a GND or Wikidata ID.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from functools import lru_cache

from catalogue.dominant_name_links import Candidate, name_string
from catalogue.name_linking import _Index, _kind, compatible, name_key
from catalogue.works.clustering import GENERIC_TITLES
from catalogue.works.matching import TEMPO_WORDS
from catalogue.works.text import normalize
from catalogue.works.titles import parse_title

METHOD = "title_person"
MIN_CREDITS = 1
SHARE = 0.90


# ------------------------------------------------------------------ titles

def _is_generic(key: str) -> bool:
    words = key.split()
    return key in GENERIC_TITLES or set(words) <= TEMPO_WORDS or all(w.isdigit() for w in words)


@lru_cache(maxsize=200_000)
def _parsed(title: str | None, source: str) -> tuple[int, tuple[str, ...]]:
    """(number of sides the title covers, its keys)"""
    segments = parse_title(title, source)
    keys: dict[str, None] = {}
    for segment in segments:
        if _is_generic(normalize(segment.title)):     # then its subtitle ("lateinisch") names no work either
            continue
        keys.update((key, None) for text in (segment.title, *segment.translations)
                    if not _is_generic(key := normalize(text)))
    return len(segments), tuple(keys)


def title_keys(title: str | None, source: str) -> tuple[str, ...]:
    """The comparable titles of a side: main titles and translations, without generic ones."""
    return _parsed(title, source)[1]


def one_side(title: str | None, source: str) -> bool:
    return _parsed(title, source)[0] == 1


# ------------------------------------------------------------------ evidence

class TitleEvidence:
    """The authority author credits per title and surname, and the persons they name."""

    def __init__(self, people: Iterable[dict], credits: Iterable[dict], wanted: Collection[tuple[str, str]]):
        """people: id, name, birth_text, has_id, kind; credits: source, title, name_as_credited, person_id, n
        (authority credits in authoring roles). wanted: the (title key, surname) pairs of the credits to
        decide; everything else is dropped while reading."""
        surnames = {surname for _, surname in wanted}
        usable = {r["id"]: Candidate(r["name"], r["birth_text"], r["has_id"], r["kind"]) for r in people
                  if r["kind"] == "person" and (r["has_id"] or name_key(r["name"]).given)}
        self.people: dict[int, Candidate] = {}
        # Rows are numbered, so that an entry found through its title and its translation counts once.
        self._rows: dict[tuple[str, str], list[tuple[int, str, int, int]]] = defaultdict(list)
        for number, r in enumerate(credits):
            surname, person_id = name_key(r["name_as_credited"]).surname, r["person_id"]
            if surname not in surnames or person_id not in usable:
                continue
            for key in title_keys(r["title"], r["source"]):
                if (key, surname) in wanted:
                    self._rows[key, surname].append((number, r["source"], person_id, r["n"]))
                    self.people[person_id] = usable[person_id]

    def of(self, name: str, title: str | None, source: str) -> Counter:
        """Credits per person for this title and surname, without those of the credit's own source."""
        surname = name_key(name).surname
        rows = {row for key in title_keys(title, source) for row in self._rows.get((key, surname), ())}
        counts: Counter = Counter()
        for _, other, person_id, n in rows:
            if other != source:
                counts[person_id] += n
        return counts


# ------------------------------------------------------------------ decision

def _birth_year(person: Candidate) -> str | None:
    found = re.search(r"\d{4}", person.birth or "")
    return found.group() if found else None


def _is_rival(person: Candidate, other: Candidate) -> bool:
    """Another identified person, not a duplicate entry: the name differs, or the birth years do."""
    if not other.identified:
        return False
    years = {_birth_year(person), _birth_year(other)} - {None}
    return name_string(person.name) != name_string(other.name) or len(years) > 1


def _given_name_fits(name: str, person_id: int, person: Candidate, index: _Index) -> bool:
    key, main = name_key(name), name_key(person.name)
    if not key.given and not key.suffix:
        return True
    group = index.by_surname.get(key.surname, {}).get(person_id)
    if group is None or group.fits(key) != "fit":
        return False
    return main.surname != key.surname or compatible(key, main)


def decide(name: str, title: str | None, source: str, evidence: TitleEvidence, index: _Index) -> int | None:
    """The person an open author credit of this source names, or None."""
    if not one_side(title, source):
        return None
    counts = evidence.of(name, title, source)
    total = sum(counts.values())
    if total < MIN_CREDITS:
        return None
    person_id = max(counts, key=lambda p: (counts[p], -p))
    person = evidence.people[person_id]
    if counts[person_id] < SHARE * total:
        return None
    if any(p != person_id and _is_rival(person, evidence.people[p]) for p in counts):
        return None
    if not _given_name_fits(name, person_id, person, index):
        return None
    given = name_key(name).given
    if not person.identified and not (given and _kind(given[0]) == "full"):
        return None
    return person_id

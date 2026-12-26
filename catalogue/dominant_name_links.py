"""Link an open credit to the person who dominates its name (issue #364, build step B3c).

Spec: docs/superpowers/specs/2026-12-26-dominant-name-linking-364.md (approved by the owner 2026-12-26).

catalogue.name_linking links a name only when exactly one person fits, so one stray entry ("I.
Berlin", 1 credit) blocks a famous name. Here the authority credits written the same way decide:
a credit that is still open links to person P when, among the authority credits with the same name
string and the same kind of role, at least MIN_CREDITS remain and P holds at least SHARE of them.

- For a surname alone, persons known only by a surname and without a GND or Wikidata ID do not count.
- P is of kind `person`; a surname alone, an initial or an abbreviation needs a P with such an ID.
- Namesake guard: no link when other identified persons hold RIVAL_SHARE or more of the credits
  ("Johann Strauss": the son dominates, but the father is there too).
- No link when the side itself says otherwise: a composer of its linked work, or a person linked by
  authority on its own recording, fits the name and is someone else.

Only authority links are evidence, so the rule never confirms itself. The links are marked
link_method = 'dominant_name' and are evidence for nothing: not for recording merges, disc
merges or work links. They are never sticky: each run re-evaluates the ones in scope.
"""

import re
import unicodedata
from collections.abc import Collection, Mapping
from functools import lru_cache
from typing import NamedTuple

from catalogue.name_linking import _Index, _kind, compatible, name_key
from catalogue.roles import AUTHORING

METHOD = "dominant_name"
MIN_CREDITS = 3
SHARE = 0.95
RIVAL_SHARE = 0.01


class Candidate(NamedTuple):
    """What the rule needs to know about a person. identified: has a GND or Wikidata ID."""
    name: str
    birth: str | None
    identified: bool
    kind: str


@lru_cache(maxsize=1_000_000)
def name_string(name: str) -> str:
    """The credited name as one comparable string: a trailing Discogs number dropped, 'Surname, Given'
    turned round, no accents, case or punctuation. Unlike name_key it keeps every word."""
    text = re.sub(r"\s*\(\d+\)\s*$", "", name or "")
    if text.count(",") == 1:
        surname, given = text.split(",")
        text = f"{given} {surname}"
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[^\w]+", " ", plain.casefold()).strip()


def role_kind(category: str | None) -> str | None:
    """The kind of role whose credits are compared; None: an ensemble credit, not decided here."""
    if category == "ensemble":
        return None
    return "authoring" if category in AUTHORING else "performing"


def _is_rival(person: Candidate, other: Candidate) -> bool:
    """Another identified person, not a duplicate entry of `person`: the birth dates differ (a missing
    one is different) and the name is the same or incompatible, not just a shorter form."""
    if not other.identified or other.birth == person.birth:
        return False
    return (name_string(other.name) == name_string(person.name)
            or not compatible(name_key(other.name), name_key(person.name)))


def dominant(name: str, counts: Mapping[int, int], people: Mapping[int, Candidate]) -> int | None:
    """The person who dominates the name, from the authority credits per person that carry the same
    name string in the same kind of role."""
    if not name_string(name):
        return None
    given = name_key(name).given
    if not given:
        counts = {p: n for p, n in counts.items() if people[p].identified or name_key(people[p].name).given}
    total = sum(counts.values())
    if total < MIN_CREDITS:
        return None
    person_id = max(counts, key=lambda p: (counts[p], -p))
    person = people[person_id]
    if counts[person_id] < SHARE * total or person.kind != "person":
        return None
    if not person.identified and (not given or _kind(given[0]) != "full"):
        return None
    rivals = sum(n for p, n in counts.items() if p != person_id and _is_rival(person, people[p]))
    return None if rivals >= RIVAL_SHARE * total else person_id


def contradicted(name: str, person_id: int, on_side: Collection[int], index: _Index) -> bool:
    """Whether these persons of the side (its works' composers, or the persons on its recording) speak
    against person_id: another one fits the name and person_id is not among them."""
    if person_id in on_side:
        return False
    key = name_key(name)
    groups = index.by_surname.get(key.surname, {})
    return any(p in groups and groups[p].fits(key) is not None for p in on_side)

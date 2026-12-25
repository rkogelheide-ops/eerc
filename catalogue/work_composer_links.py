"""Link surname-only credits to the composer of the linked work (rule W, issue #299).

Spec: docs/superpowers/specs/2026-12-25-surname-linking-299.md (approved by the owner 2026-12-25).

A library credit that names only a surname ("Wagner", "von Wagner", "Strauß") in an authoring
role (author, composer, lyricist, arranger) links to person P when the credit's mention has a
non-rejected work link found from the side's own credits (composer_exact, parent_part,
composer_variant, composer_person or composer_fuzzy), the composer of that work is P, P's name
variants have the credit's surname, and P is the only person that fits across all such work
links of the mention. An `author` credit linked this way is shown as `composer`. The recording
is not looked at.

Decision 2: for a shared surname - one that at least two persons with a GND or Wikidata ID who
are known in an authoring role have in common (Wagner, Mozart, Strauss, Bach) - a work link
that only composer_fuzzy found does not count.

Rule W is an owner decision of 2026-12-25 and an exception to decision V2 of
catalogue.name_linking (a surname alone links only to the one identified author in the whole
catalogue): here the linked work picks the person. The links are marked
link_method = 'work_composer'. Like name links they are never sticky: each run re-evaluates
the ones in scope and removes those that no longer hold. Only rows whose link changes are
written.
"""

from typing import NamedTuple

from catalogue.name_linking import _Index, linkable, name_key
from catalogue.roles import AUTHORING

METHOD = "work_composer"
ALLOWED_METHODS = ("composer_exact", "parent_part", "composer_variant", "composer_person", "composer_fuzzy")
FUZZY = "composer_fuzzy"


class WorkLink(NamedTuple):
    """One counting work link of a mention: the work's composer and how the link was found."""
    composer_id: int
    method: str


def shared_surname(surname: str, index: _Index) -> bool:
    """At least two persons with this surname have a GND or Wikidata ID and an authoring role."""
    identified = [p for p in index.by_surname.get(surname, {})
                  if p in index.has_id and index.categories.get(p, set()) & AUTHORING]
    return len(identified) >= 2


def decide(name: str, category: str | None, links: list[WorkLink], index: _Index) -> tuple[int, str] | None:
    """(person_id, role_category) for a credit under rule W, or None."""
    category = category or "author"
    if category not in AUTHORING or not linkable(name):
        return None
    key = name_key(name)
    if key.given:
        return None
    groups = index.by_surname.get(key.surname, {})
    methods: dict[int, set[str]] = {}
    for link in links:
        group = groups.get(link.composer_id)
        if link.method in ALLOWED_METHODS and group is not None and group.fits(key) is not None:
            methods.setdefault(link.composer_id, set()).add(link.method)
    if methods and shared_surname(key.surname, index):
        methods = {p: m for p, m in methods.items() if m != {FUZZY}}
    if len(methods) != 1:
        return None
    (person_id,) = methods
    return person_id, "composer" if category == "author" else category

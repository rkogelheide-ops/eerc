"""The person rules of the build, in build order, as the lab calls them (#366).

Each rule wraps the function the build step uses; none is written again here. What stands here is
the scope a step sets in its SQL (which credits it looks at) and what its decision depends on, so
that equal cases are decided once. A new rule is one more entry in RULES at its place in the build.
"""

from collections.abc import Callable, Hashable
from typing import NamedTuple

from catalogue.disc_side_links import METHOD as DISC_SIDE
from catalogue.disc_side_links import decide as decide_by_copy
from catalogue.dominant_name_links import METHOD as DOMINANT_NAME
from catalogue.dominant_name_links import Evidence, link_on_side
from catalogue.name_linking import NAME_METHODS, _author_category, _decide, _Index
from catalogue.roles import AUTHORING
from catalogue.title_person_links import METHOD as TITLE_PERSON
from catalogue.title_person_links import TitleEvidence
from catalogue.title_person_links import decide as decide_by_title
from catalogue.work_composer_links import METHOD as WORK_COMPOSER
from catalogue.work_composer_links import WorkLink
from catalogue.work_composer_links import decide as decide_by_work


class Credit(NamedTuple):
    """A credit without a source ID, as it was before any link by name."""
    mention_id: int
    position: int
    name: str
    category: str | None
    source: str
    holding: bool
    recording_id: int | None    # the mention's own recording
    own_ok: bool                # the mention counts on that recording
    title: str | None


class Side(NamedTuple):
    """What else is known about the credit's side."""
    present: dict[int, set[str]]    # persons linked by authority on the recording, with their categories
    works: list[WorkLink]           # composers of the side's works
    # persons that other records credit by authority on the same side of the disc, with their categories
    copies: dict[int, set[str]] = {}


NO_SIDE = Side({}, [])


class Knowledge(NamedTuple):
    """What the rules know about the whole catalogue."""
    index: _Index
    evidence: Evidence
    titles: TitleEvidence


class Decision(NamedTuple):
    person_id: int
    method: str
    category: str | None


class Rule(NamedTuple):
    name: str
    step: str                       # the build step that applies it
    methods: tuple[str, ...]        # its link methods
    decide: Callable[[Credit, Side, Knowledge], Decision | None]
    key: Callable[[Credit, Side], Hashable | None]   # all the decision depends on; None: decide each time


def _by_name(credit: Credit, side: Side, known: Knowledge) -> Decision | None:
    found = _decide({"name": credit.name, "category": credit.category, "own_ok": credit.own_ok}, side.present, known.index)
    return Decision(*found) if found else None


def _by_title(credit: Credit, side: Side, known: Knowledge) -> Decision | None:
    if not credit.holding or credit.category not in AUTHORING:
        return None
    person_id = decide_by_title(credit.name, credit.title, credit.source, known.titles, known.index)
    if person_id is None:
        return None
    category = _author_category(person_id, known.index) if credit.category == "author" else credit.category
    return Decision(person_id, TITLE_PERSON, category)


def _by_work(credit: Credit, side: Side, known: Knowledge) -> Decision | None:
    if not credit.holding or credit.category not in AUTHORING:
        return None
    found = decide_by_work(credit.name, credit.category, side.works, known.index)
    return Decision(found[0], WORK_COMPOSER, found[1]) if found else None


def _by_dominance(credit: Credit, side: Side, known: Knowledge) -> Decision | None:
    if credit.category == "ensemble":
        return None
    person_id = known.evidence.person(credit.name, credit.category)
    if person_id is None:
        return None
    composers = {link.composer_id for link in side.works}
    persons = {p for p, roles in side.present.items() if roles - {"ensemble"}}
    found = link_on_side(credit.name, credit.category, person_id, composers, persons, known.index)
    return Decision(found[0], DOMINANT_NAME, found[1]) if found else None


def _by_copy(credit: Credit, side: Side, known: Knowledge) -> Decision | None:
    found = decide_by_copy(credit.name, credit.category, side.copies, known.index)
    return Decision(found[0], DISC_SIDE, found[1]) if found else None


RULES = (
    Rule("name", "B2", NAME_METHODS, _by_name,
         lambda credit, side: None if side.present else (credit.name, credit.category)),
    Rule("title_person", "B2b", (TITLE_PERSON,), _by_title,
         lambda credit, side: (credit.name, credit.category, credit.source, credit.holding, credit.title)),
    Rule("work_composer", "B3b", (WORK_COMPOSER,), _by_work,
         lambda credit, side: None if side.works else ()),          # without a work nothing is decided
    Rule("dominant_name", "B3c", (DOMINANT_NAME,), _by_dominance,
         lambda credit, side: None if side.present or side.works else (credit.name, credit.category)),
    Rule("disc_side", "B5c", (DISC_SIDE,), _by_copy,
         lambda credit, side: None if side.copies else ()),         # without a copy nothing is decided
)


class Chain:
    """The rules one after the other: each sees only what the ones before left open."""

    def __init__(self, knowledge: Knowledge, rules: tuple[Rule, ...] = RULES):
        self.knowledge, self.rules = knowledge, rules
        self._decided: list[dict] = [{} for _ in rules]

    def decide(self, credit: Credit, side: Side) -> Decision | None:
        for rule, decided in zip(self.rules, self._decided):
            key = rule.key(credit, side)
            if key is None:
                found = rule.decide(credit, side, self.knowledge)
            elif key in decided:
                found = decided[key]
            else:
                found = decided[key] = rule.decide(credit, side, self.knowledge)
            if found is not None:
                return found
        return None

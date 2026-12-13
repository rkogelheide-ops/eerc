"""Local works for sides that match no anchor work, and sides that carry no musical work.

A local work is keyed by '<composer key>|<normalised title>' ('-' for no composer), so a
rebuild finds the same row (stable public id). Owner rule (spec, "Decisions by the
owner"): a local work exists only with a known composer or with at least 2 sides; a
generic title ("Ave Maria", "Potpourri", "Marsch") without a composer never forms one,
since sides of different composers would fall together.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from catalogue.works.model import TitleSegment
from catalogue.works.text import fold, normalize
from catalogue.works.titles import FORMS

GENERIC_TITLES = frozenset(normalize(t) for t in FORMS + (
    "ave maria", "serenade", "serenata", "ständchen", "wiegenlied", "berceuse", "lullaby", "ouverture",
    "overture", "intermezzo", "menuett", "minuet", "gavotte", "barcarole", "nocturne", "romance", "romanze",
    "elegie", "melodie", "melody", "humoreske", "medley", "instrumental", "untitled", "unbekannt",
    "titel unbekannt", "ohne titel", "unknown", "song", "valse", "polka", "mazurka", "galopp", "rheinländer",
    "schottisch", "ländler", "präludium", "prelude", "fuge", "étude", "etude", "impromptu", "rhapsodie",
    # liturgical texts and bare genre names: set by many composers (issue #105 sample)
    "gloria", "kyrie", "credo", "sanctus", "benedictus", "agnus dei", "stabat mater", "magnificat",
    "te deum", "requiem", "miserere", "pater noster", "vater unser", "halleluja", "hallelujah", "sonata",
    "sonate", "sonatine", "partita", "suite", "sinfonia", "symphonie", "symphony", "konzert", "concerto",
    "quartett", "quartet", "trio", "chaconne", "passacaglia", "toccata", "scherzo", "rondo", "finale",
    # genre names with composer-less local works of mixed pieces (issue #121, counted 2026-12-13)
    "mattinata", "canzonetta", "sérénade espagnole", "siciliana", "tarantella", "notturno", "aubade", "romanza",
    "barcarola", "habanera",
))
NON_MUSICAL_WORDS = frozenset({
    "rezitation", "recitation", "vortrag", "rede", "speech", "ansprache", "gedicht", "sketch",
    "gerausch", "gerausche", "vogelstimmen",
})
NON_MUSICAL_PHRASES = ("sound effects",)


@dataclass(frozen=True)
class UnmatchedSide:
    mention_id: int
    segment: TitleSegment
    composer_key: str | None


@dataclass
class LocalWorkPlan:
    work_key: str
    title: str
    composer_key: str | None
    mention_ids: list[int]
    variants: list[str] = field(default_factory=list)


def is_non_musical(title: str | None, role_categories: set[str]) -> bool:
    """Speech, recitation or sound effects, and no composer credited."""
    if not title or "composer" in role_categories:
        return False
    folded = fold(title)
    return bool(NON_MUSICAL_WORDS & set(folded.split())) or any(p in folded for p in NON_MUSICAL_PHRASES)


def local_work_key(composer_key: str | None, title: str) -> str:
    return f"{composer_key or '-'}|{normalize(title)}"


def split_key(key: str) -> tuple[str | None, str]:
    """(composer key or None, normalised title) of a local work key."""
    composer, _, title = key.partition("|")
    return (None if composer == "-" else composer), title


def plan_local_works(unmatched: Iterable[UnmatchedSide]) -> list[LocalWorkPlan]:
    """One plan per key that qualifies (composer known, or >= 2 sides and not a generic title)."""
    groups: dict[str, list[UnmatchedSide]] = defaultdict(list)
    for side in unmatched:
        if normalize(side.segment.title):
            groups[local_work_key(side.composer_key, side.segment.title)].append(side)
    plans = []
    for key, sides in sorted(groups.items()):
        composer, title = split_key(key)
        mention_ids = sorted({s.mention_id for s in sides})
        if composer is None and (len(mention_ids) < 2 or title in GENERIC_TITLES):
            continue
        sides.sort(key=lambda s: s.mention_id)
        variants = list(dict.fromkeys(t for s in sides for t in s.segment.translations if normalize(t)))
        plans.append(LocalWorkPlan(key, sides[0].segment.title, composer, mention_ids, variants))
    return plans

"""Decide which recordings with the same matrix in different label scopes are one recording.

Issue #104 part (a). A matrix number is only unique inside a series (a "scope":
"gramophone", "label:14", "decca", ...). Two recordings with the same matrix in
different scopes are merged only when the records' own facts agree.

Evidence per pair (all of it taken from source facts; derived facts never count
as evidence, which the DB queries of the later task enforce):

- title:     title similarity (trigram), compared with TITLE_THRESHOLD
- performer: a shared performer credit, matched only by the methods in
             EVIDENCE_PERSON_METHODS and the roles in PERFORMER_ROLES
- work:      a shared work

Classes:

- strong: similar title AND (shared performer OR shared work). Merged.
- weak:   a similar title alone, or performer AND work without a similar title.
          Not merged; only reported.
- None:   anything else, e.g. a shared performer alone.

Why a shared person alone is not enough: the control with the same scope pairs
but the number shifted by one (n vs n+1, 3,000 pairs; spec "Findings") shows
similar title in 19 % and a shared person in 44 %. Neighbouring matrices are
often the same artist, so a person says little. A false merge is worse than a
missed one, so only the strong class is merged.

Strong pairs are united transitively into groups. A group that spans more than
MAX_GROUP_SCOPES distinct scopes is held back for review instead of merged.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from catalogue.linking import TITLE_THRESHOLD

PERFORMER_ROLES = ("performer", "vocal", "instrumental", "ensemble", "conductor", "accompanist")
EVIDENCE_PERSON_METHODS = ("authority", "unique_name")
MAX_GROUP_SCOPES = 4


@dataclass(frozen=True)
class PairEvidence:
    a: int  # recording id, a < b
    b: int
    scope_a: str
    scope_b: str
    title: float
    performer: bool
    work: bool


@dataclass(frozen=True)
class Group:
    members: tuple[int, ...]
    target: int
    pairs: tuple[PairEvidence, ...]


def classify(e: PairEvidence, title_threshold: float = TITLE_THRESHOLD) -> Literal["strong", "weak"] | None:
    similar = e.title >= title_threshold
    if similar and (e.performer or e.work):
        return "strong"
    if similar or (e.performer and e.work):
        return "weak"
    return None


def plan_groups(strong: list[PairEvidence], mention_counts: dict[int, int]) -> tuple[list[Group], list[Group]]:
    """Union the strong pairs; return (merged, held_back) groups."""
    parent: dict[int, int] = {}

    def find(x: int) -> int:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for p in strong:
        parent[find(p.a)] = find(p.b)

    pairs_by_root: dict[int, list[PairEvidence]] = defaultdict(list)
    members_by_root: dict[int, set[int]] = defaultdict(set)
    for p in strong:
        root = find(p.a)
        pairs_by_root[root].append(p)
        members_by_root[root].update((p.a, p.b))

    merged: list[Group] = []
    held_back: list[Group] = []
    for root in sorted(members_by_root, key=lambda r: min(members_by_root[r])):
        members = tuple(sorted(members_by_root[root]))
        target = min(members, key=lambda m: (-mention_counts.get(m, 0), m))
        pairs = tuple(pairs_by_root[root])
        group = Group(members, target, pairs)
        scopes = {s for p in pairs for s in (p.scope_a, p.scope_b)}
        (held_back if len(scopes) > MAX_GROUP_SCOPES else merged).append(group)
    return merged, held_back

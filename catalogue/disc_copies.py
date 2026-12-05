"""Pure comparison and grouping of disc copies across sources (merge-discs v2).

Implements the spec section "The rule" in
docs/superpowers/specs/2026-12-05-disc-merge-v2-design.md: two units that share a
disc key are joined when their sides agree completely, and joined units merge only
if one disc key is common to the whole group. No database access here.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import combinations

# ("r", recording_id) or ("k", scope-free matrix key)
Identity = tuple[str, object]

MAX_KEY_UNITS = 200


@dataclass(frozen=True)
class Unit:
    records: tuple[int, ...]
    keys: frozenset[str]
    sides: tuple[frozenset[Identity], ...]


def side_classes(sides: Iterable[frozenset[Identity]]) -> list[frozenset[Identity]]:
    """Union the sides that share an identity; sides without identity stay separate."""
    classes: list[frozenset[Identity]] = []
    for side in sides:
        merged = set(side)
        if side:
            rest = []
            for cls in classes:
                if cls & merged:
                    merged |= cls
                else:
                    rest.append(cls)
            classes = rest
        classes.append(frozenset(merged))
    return classes


def _covers(a: list[frozenset[Identity]], b: list[frozenset[Identity]]) -> bool:
    return all(any(x & y for y in b) for x in a)


def compare(a: Unit, b: Unit) -> str:
    """Return "join" or the reason why two units sharing a key stay apart."""
    return _compare_classes(side_classes(a.sides), side_classes(b.sides))


def _compare_classes(ca: list[frozenset[Identity]], cb: list[frozenset[Identity]]) -> str:
    if len(ca) < 2 or len(cb) < 2 or not all(ca) or not all(cb):
        return "not_comparable"
    a_in_b, b_in_a = _covers(ca, cb), _covers(cb, ca)
    if a_in_b and b_in_a:
        return "join"
    if a_in_b or b_in_a:
        return "side_count"
    if not any(x & y for x in ca for y in cb):
        return "different"
    return "one_side"


@dataclass(frozen=True)
class CopyGrouping:
    merged: list[tuple[int, ...]]
    unmerged: dict[str, list[tuple[int, ...]]]


def _find(parent: list[int], i: int) -> int:
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def group_copies(
    units: Sequence[Unit],
    rejected: set[frozenset[int]],
    confirmed: set[frozenset[int]],
) -> CopyGrouping:
    """Group unit indices into discs; decisions are pairs of record ids."""
    unit_of = {r: i for i, u in enumerate(units) for r in u.records}

    def unit_pairs(decisions: set[frozenset[int]]) -> set[tuple[int, int]]:
        pairs = set()
        for d in decisions:
            idx = {unit_of[r] for r in d if r in unit_of}
            if len(idx) == 2:
                pairs.add(tuple(sorted(idx)))
        return pairs

    rejected_pairs = unit_pairs(rejected)
    confirmed_pairs = unit_pairs(confirmed)

    unmerged: dict[str, list[tuple[int, ...]]] = defaultdict(list)
    buckets: dict[str, list[int]] = defaultdict(list)
    for i, u in enumerate(units):
        for key in u.keys:
            buckets[key].append(i)

    classes: dict[int, list[frozenset[Identity]]] = {}    # side classes per unit, computed once

    def classes_of(i: int) -> list[frozenset[Identity]]:
        if i not in classes:
            classes[i] = side_classes(units[i].sides)
        return classes[i]

    edges: set[tuple[int, int]] = set()
    seen: set[tuple[int, int]] = set()
    for key in sorted(buckets):
        members = buckets[key]
        if len(members) > MAX_KEY_UNITS:
            unmerged["key_too_large"].append(tuple(members))
            continue
        for pair in combinations(sorted(members), 2):
            if pair in seen:
                continue
            seen.add(pair)
            if pair in rejected_pairs:
                unmerged["decision"].append(pair)
                continue
            if pair in confirmed_pairs:
                continue  # added below as a confirmed edge
            result = _compare_classes(classes_of(pair[0]), classes_of(pair[1]))
            if result == "join":
                edges.add(pair)
            else:
                unmerged[result].append(pair)
    confirmed_edges = confirmed_pairs - rejected_pairs
    edges |= confirmed_edges

    parent = list(range(len(units)))
    for i, j in edges:
        parent[_find(parent, i)] = _find(parent, j)
    components: dict[int, list[int]] = defaultdict(list)
    for i in {i for e in edges for i in e}:
        components[_find(parent, i)].append(i)

    merged: list[tuple[int, ...]] = []
    for members in components.values():
        group = tuple(sorted(members))
        member_set = set(group)
        if any(i in member_set and j in member_set for i, j in rejected_pairs):
            unmerged["decision"].append(group)
            continue
        has_confirmed = any(i in member_set and j in member_set for i, j in confirmed_edges)
        common = frozenset.intersection(*(units[i].keys for i in group))
        if not has_confirmed and not common:
            unmerged["several_numbers"].append(group)
            continue
        merged.append(group)
    merged.sort()
    return CopyGrouping(merged=merged, unmerged=dict(unmerged))

"""Pure comparison and grouping of disc copies across sources (merge-discs v2).

Implements the spec section "The rule" in
docs/superpowers/specs/2026-12-05-disc-merge-v2-design.md and in
docs/superpowers/specs/2026-12-31-disc-sides-254.md: two units that share a disc key are joined
when their sides agree completely, by matrix or, where matrices are missing, by title. Units
joined by the rule merge only if one disc key is common to all of them, and joins without full
matrix evidence never bring contradicting units together; hand-confirmed pairs join without the rule.
join_doubt and doubtful_joins flag merged groups for the report's hand check. No database
access here.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from itertools import combinations

from catalogue.disc_sides import DiscSide, Identity, match_sides

MAX_KEY_UNITS = 200
# The results of compare that join two units: by all matrices, or by weaker evidence.
WEAK_JOINS = frozenset({"join_spellings", "join_titles"})
JOINS = WEAK_JOINS | {"join"}
# The results that keep two units apart whatever other units say; other reasons only miss evidence.
CONTRADICTIONS = frozenset({"different", "one_side", "matrix_differs", "numbers_differ"})


@dataclass(frozen=True)
class Unit:
    records: tuple[int, ...]
    keys: frozenset[str]
    sides: tuple[frozenset[Identity], ...]      # per mention
    listed: tuple[DiscSide, ...] = ()           # the sides as the records list them, with their titles


def without_matrices(unit: Unit) -> Unit:
    """The unit as if no matrix were known: the controls of the rule lab hide what is already decided."""
    return replace(unit, sides=(frozenset(),) * len(unit.sides),
                   listed=tuple(replace(side, identities=frozenset()) for side in unit.listed))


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
    """Return one of JOINS or the reason why two units sharing a key stay apart."""
    return _compare(a, b, side_classes(a.sides), side_classes(b.sides))


def _compare(a: Unit, b: Unit, ca: list[frozenset[Identity]], cb: list[frozenset[Identity]]) -> str:
    """compare() with the side classes of the units. The matrices decide first; titles are only asked
    where matrices are missing."""
    result = _compare_classes(ca, cb)
    if result == "side_count":
        # Two matrices a record lists under one letter are two spellings of one side. Only asked now: some
        # SLUB records list both matrices of the disc under one letter, and those join above.
        la, lb = (side_classes(s.identities for s in unit.listed) for unit in (a, b))
        if len(la) == len(lb) and _compare_classes(la, lb) == "join":
            return "join_spellings"
    elif result == "not_comparable":
        return match_sides(a.listed, b.listed)
    return result


def _compare_classes(ca: list[frozenset[Identity]], cb: list[frozenset[Identity]]) -> str:
    if len(ca) < 2 or len(cb) < 2 or not all(ca) or not all(cb):
        return "not_comparable"
    a_in_b, b_in_a = _covers(ca, cb), _covers(cb, ca)
    # Mutual cover is a one-to-one match: each recording carries at most one "k" identity, so a
    # class of one unit meets at most one class of the other and the classes pair one-to-one.
    if a_in_b and b_in_a:
        return "join"
    if a_in_b or b_in_a:
        return "side_count"
    if not any(x & y for x in ca for y in cb):
        return "different"
    return "one_side"


def _number(disc_key: str) -> str:
    """The digits of a disc key's catalogue body ("columbia#|39750|" -> "39750"), no leading zeros."""
    return "".join(re.findall(r"\d", disc_key.split("#", 1)[-1])).lstrip("0")


def join_doubt(a: Unit, b: Unit) -> str | None:
    """Why a join of two units should be checked by hand, or None.

    A pair of agreeing side classes is doubtful when it agrees by recording id only (raw-keyed
    recordings, no "k" identity) or when every scope-free key it agrees on holds the number of a
    disc key both units share as a digit run ("|39750|A" under "columbia#|39750|": the matrix is
    likely the catalogue number). The join is doubtful when any of its agreeing pairs is: a join
    with one genuine and one doubtful side rests on one side only. Reasons: "raw_only",
    "number_in_matrix", or "raw_or_number" when its doubtful pairs mix both. No rule change:
    report only."""
    numbers = {n for n in map(_number, a.keys & b.keys) if n}
    kinds = set()
    for x in side_classes(a.sides):
        for y in side_classes(b.sides):
            shared = x & y
            if not shared:
                continue
            keys = [str(v) for t, v in shared if t == "k"]
            if not keys:
                kinds.add("raw_only")
            elif all(numbers & {d.lstrip("0") for d in re.findall(r"\d+", k)} for k in keys):
                kinds.add("number_in_matrix")
    if not kinds:
        return None
    return kinds.pop() if len(kinds) == 1 else "raw_or_number"


@dataclass(frozen=True)
class CopyGrouping:
    merged: list[tuple[int, ...]]
    unmerged: dict[str, list[tuple[int, ...]]]
    # pair -> what joined it: the result of the rule or "confirmed"; also pairs whose group was blocked later
    joined: dict[tuple[int, int], str] = field(default_factory=dict)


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
    """Group unit indices into discs; decisions are pairs of record ids.

    Units sharing a disc key whose sides agree are joined by a rule edge. The common-key check
    applies to each sub-group connected by "join" edges alone: one that shares no disc key is
    reported under several_numbers and its units stay apart (as single units). Then the edges of
    WEAK_JOINS connect these sub-groups and further units. A group they form loses them, and falls
    back to its sub-groups, when it shares no disc key (several_numbers) or when it, together with
    the units confirmed pairs add, holds a rejected pair or a pair with one of CONTRADICTIONS
    (contradiction). Confirmed pairs
    then join units or valid rule sub-groups without any check. A group holding a rejected pair
    is reported once under decision; a rejected pair outside such a group is reported as a pair.
    """
    unit_of = {r: i for i, u in enumerate(units) for r in u.records}

    def unit_pairs(decisions: set[frozenset[int]]) -> set[tuple[int, int]]:
        pairs = set()
        for d in decisions:
            idx = {unit_of[r] for r in d if r in unit_of}
            if len(idx) == 2:
                pairs.add(tuple(sorted(idx)))
        return pairs

    rejected_pairs = unit_pairs(rejected)
    confirmed_pairs = unit_pairs(confirmed) - rejected_pairs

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

    rule_edges: dict[tuple[int, int], str] = {}
    contradicting: set[tuple[int, int]] = set(rejected_pairs)
    rejected_seen: list[tuple[int, int]] = []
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
                rejected_seen.append(pair)
                continue
            if pair in confirmed_pairs:
                continue  # added below as a confirmed edge
            result = _compare(units[pair[0]], units[pair[1]], classes_of(pair[0]), classes_of(pair[1]))
            if result in JOINS:
                rule_edges[pair] = result
            else:
                unmerged[result].append(pair)
                if result in CONTRADICTIONS:
                    contradicting.add(pair)

    def common_key(group: tuple[int, ...]) -> bool:
        return bool(frozenset.intersection(*(units[i].keys for i in group)))

    # Sub-groups by full matrix evidence alone; each must share one disc key.
    weak_edges = {pair for pair, result in rule_edges.items() if result in WEAK_JOINS}
    strong_edges: set[tuple[int, int]] = set()
    for group, edges in _components(len(units), rule_edges.keys() - weak_edges):
        if common_key(group):
            strong_edges |= edges
        else:
            unmerged["several_numbers"].append(group)

    for group, edges in _components(len(units), strong_edges | weak_edges):
        if not common_key(group):
            weak_edges -= edges
            unmerged["several_numbers"].append(group)
    # Confirmed pairs count here: a weak join must not reach a contradicting unit through one.
    for group, edges in _components(len(units), strong_edges | weak_edges | confirmed_pairs):
        if edges & weak_edges and any(pair in contradicting for pair in combinations(group, 2)):
            weak_edges -= edges
            unmerged["contradiction"].append(group)
    valid_edges = strong_edges | weak_edges

    merged: list[tuple[int, ...]] = []
    blocked: list[tuple[int, ...]] = []
    for group, _ in _components(len(units), valid_edges | confirmed_pairs):
        member_set = set(group)
        if any(i in member_set and j in member_set for i, j in rejected_pairs):
            blocked.append(group)
        else:
            merged.append(group)
    in_blocked = [set(g) for g in blocked]
    unmerged["decision"] += blocked + [p for p in rejected_seen if not any(set(p) <= g for g in in_blocked)]
    if not unmerged["decision"]:
        del unmerged["decision"]
    merged.sort()
    return CopyGrouping(merged=merged, unmerged=dict(unmerged),
                        joined=rule_edges | dict.fromkeys(sorted(confirmed_pairs), "confirmed"))


def _components(n: int, edges: set[tuple[int, int]]) -> list[tuple[tuple[int, ...], set[tuple[int, int]]]]:
    """Connected components (union-find over n units) of the units the edges touch, each with its
    edges; sorted by first unit."""
    parent = list(range(n))
    for i, j in edges:
        parent[_find(parent, i)] = _find(parent, j)
    members: dict[int, list[int]] = defaultdict(list)
    for i in sorted({i for e in edges for i in e}):
        members[_find(parent, i)].append(i)
    own_edges: dict[int, set[tuple[int, int]]] = defaultdict(set)
    for e in edges:
        own_edges[_find(parent, e[0])].add(e)
    return sorted(((tuple(m), own_edges[root]) for root, m in members.items()), key=lambda c: c[0])


def doubtful_joins(units: Sequence[Unit], merged: Iterable[tuple[int, ...]]) -> dict[str, list[tuple[int, ...]]]:
    """Merged groups with at least one doubtful rule join (join_doubt) between two of their units
    that share a disc key, by reason (several reasons joined with "+")."""
    out: dict[str, list[tuple[int, ...]]] = defaultdict(list)
    for group in merged:
        reasons = set()
        for i, j in combinations(group, 2):
            a, b = units[i], units[j]
            if a.keys & b.keys and compare(a, b) == "join":
                reason = join_doubt(a, b)
                if reason:
                    reasons.add(reason)
        if reasons:
            out["+".join(sorted(reasons))].append(group)
    return dict(out)

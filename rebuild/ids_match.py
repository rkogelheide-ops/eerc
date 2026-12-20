"""Which registry ID each group of a build takes (docs/superpowers/specs/2026-12-20-stable-ids-design.md).

Anchor pairs first, then by shared members (more first), the older ID winning a tie; one to one.
A pair without an anchor counts only if the shared members are more than half of either group.
An old ID left over redirects to the group holding most of its members, or is gone without any.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Pair:
    old: int        # registry ID, active today
    new: int        # build ID of a public group
    anchor: bool
    shared: int     # members both hold


@dataclass
class Assignment:
    carried: dict[int, int] = field(default_factory=dict)     # new build ID -> old registry ID
    by_anchor: set[int] = field(default_factory=set)          # new build IDs carried through an anchor pair
    redirects: dict[int, int] = field(default_factory=dict)   # old registry ID -> new build ID
    gone: set[int] = field(default_factory=set)

    def final_id(self, new: int) -> int:
        return self.carried.get(new, new)


def _qualifies(p: Pair, old_size: Mapping[int, int], new_size: Mapping[int, int]) -> bool:
    return p.anchor or 2 * p.shared > old_size.get(p.old, 0) or 2 * p.shared > new_size.get(p.new, 0)


def assign(pairs: Iterable[Pair], old_ids: Iterable[int], old_size: Mapping[int, int],
           new_size: Mapping[int, int]) -> Assignment:
    pairs = list(pairs)
    result = Assignment()
    taken: set[int] = set()
    ranked = sorted((p for p in pairs if _qualifies(p, old_size, new_size)),
                    key=lambda p: (not p.anchor, -p.shared, p.old, p.new))
    for p in ranked:
        if p.old in taken or p.new in result.carried:
            continue
        taken.add(p.old)
        result.carried[p.new] = p.old
        if p.anchor:
            result.by_anchor.add(p.new)
    best: dict[int, tuple[int, int]] = {}    # old -> (shared, new) of its most shared group
    for p in pairs:
        if p.old not in taken and p.shared > 0:
            current = best.get(p.old)
            if current is None or (p.shared, -p.new) > (current[0], -current[1]):
                best[p.old] = (p.shared, p.new)
    for old in set(old_ids) - taken:
        if old in best:
            result.redirects[old] = best[old][1]
        else:
            result.gone.add(old)
    return result

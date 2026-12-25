"""Compare a build with today: do the same members end up together?

Group ids differ between databases, so a member is compared by the members of its groups:
its signature is the set of member sets of its groups. Per kind:

    member_agreement  share of members, linked on both sides, whose signature is equal (main figure)
    pairs_*           pairs of members together in both / only today / only in the build
                      (each pair once, however many groups it shares)
    links             link methods counted on each side

Every member whose signature differs, that is linked on one side only, or that exists on one
side only, is a deviation; the report classifies them (build bug, fault of the old incremental chain (removed in #195/#236),
deliberate improvement).
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from rebuild.snapshot import Snapshot

EXAMPLE_MEMBERS = 10     # members of a group kept in a deviation
ABSENT = ("<absent>",)


@dataclass
class KindResult:
    members: int = 0
    member_agreement: float = 1.0
    pairs_both: int = 0
    pairs_today_only: int = 0
    pairs_build_only: int = 0


@dataclass(frozen=True)
class Deviation:
    kind: str
    member_key: str
    today_group: tuple[str, ...]
    build_group: tuple[str, ...]


@dataclass
class Comparison:
    kinds: dict[str, KindResult] = field(default_factory=dict)
    links: dict[str, dict[str, Counter]] = field(default_factory=dict)
    deviations: list[Deviation] = field(default_factory=list)

    def __getattr__(self, name: str) -> KindResult:
        try:
            return self.__dict__["kinds"][name]
        except KeyError as exc:
            raise AttributeError(name) from exc


def _members_of(groups: dict[str, frozenset[int]], common: set[str]) -> dict[int, frozenset[str]]:
    out: dict[int, set[str]] = defaultdict(set)
    for member, ids in groups.items():
        if member in common:
            for g in ids:
                out[g].add(member)
    return {g: frozenset(m) for g, m in out.items()}


def _example(members: frozenset[str]) -> tuple[str, ...]:
    return tuple(sorted(members)[:EXAMPLE_MEMBERS])


def _compare_kind(kind: str, today: dict[str, frozenset[int]], build: dict[str, frozenset[int]],
                  out: Comparison) -> None:
    result = KindResult()
    for member in sorted(set(today) - set(build)):
        out.deviations.append(Deviation(kind, member, ("<linked>",) if today[member] else (), ABSENT))
    for member in sorted(set(build) - set(today)):
        out.deviations.append(Deviation(kind, member, ABSENT, ("<linked>",) if build[member] else ()))
    both = set(today) & set(build)
    common = {m for m in both if today[m] and build[m]}
    t_members, b_members = _members_of(today, common), _members_of(build, common)
    agree = 0
    for member in sorted(common):
        t_sig = frozenset(t_members[g] for g in today[member])
        b_sig = frozenset(b_members[g] for g in build[member])
        if t_sig == b_sig:
            agree += 1
        else:
            out.deviations.append(Deviation(kind, member, _example(frozenset().union(*t_sig)),
                                            _example(frozenset().union(*b_sig))))
    for member in sorted(both - common):
        if today[member] or build[member]:
            out.deviations.append(Deviation(kind, member, ("<linked>",) if today[member] else (),
                                            ("<linked>",) if build[member] else ()))
    result.members = len(common)
    result.member_agreement = agree / len(common) if common else 1.0
    # distinct pairs: per member, its partners in any of its groups on each side
    both_n = today_n = build_n = 0
    for member in common:
        t_with = frozenset().union(*(t_members[g] for g in today[member])) - {member}
        b_with = frozenset().union(*(b_members[g] for g in build[member])) - {member}
        shared = len(t_with & b_with)
        both_n += shared
        today_n += len(t_with) - shared
        build_n += len(b_with) - shared
    result.pairs_both, result.pairs_today_only, result.pairs_build_only = both_n // 2, today_n // 2, build_n // 2
    out.kinds[kind] = result


def compare(today: Snapshot, build: Snapshot, kinds: set[str] | None = None) -> Comparison:
    out = Comparison()
    for kind in sorted(set(today.groups) | set(build.groups)):
        if kinds is not None and kind not in kinds:
            continue
        _compare_kind(kind, today.groups.get(kind, {}), build.groups.get(kind, {}), out)
        out.links[kind] = {
            side: Counter(m for methods in snap.methods.get(kind, {}).values() for m in methods)
            for side, snap in (("today", today), ("build", build))}
    return out


def unexplained(deviations: list[Deviation], known: dict[tuple[str, str], tuple[str, str]]) -> list[Deviation]:
    """The deviations not classified in known ((kind, member) -> (class, reason))."""
    return [d for d in deviations if (d.kind, d.member_key) not in known]

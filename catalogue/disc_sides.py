"""Which side of one disc is which side of another, by matrix or by title (#254).

Pure functions for the disc merge (catalogue.disc_copies), the disc page (catalogue.web.sides) and the
entries that share a side of a joined disc (catalogue.disc_side_links).
Specs: docs/superpowers/specs/2026-12-31-disc-sides-254.md, "The rule", and
2026-12-31-build-order-discs-381.md, "Which entries share a side".
"""

from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
from typing import NamedTuple

from catalogue.works.text import fold, normalize, trigrams_folded

# ("r", recording_id) or ("k", scope-free matrix key)
Identity = tuple[str, object]

TITLE_OVERLAP = 0.6     # share of the shorter title's trigrams; compared with other measures in the spec
_CACHED = 2**12     # the merge compares the units of one number in a row; the website must stay small
# Without i, v and x: single letters are more often words, keys or initials than numbers.
_ROMAN = {"ii": 2, "iii": 3, "iv": 4, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "xi": 11, "xii": 12}


@dataclass(frozen=True, slots=True)
class DiscSide:
    """A side as one record lists it."""
    letter: str | None
    title: str | None
    identities: frozenset[Identity]


def sides_of(mentions: Iterable[tuple[str | None, str | None, frozenset[Identity]]]) -> tuple[DiscSide, ...]:
    """The sides of one record from (letter, title, identities) per mention. Mentions with one letter are
    one side, with the longest title; a mention without a letter is a side of its own."""
    sides: dict[object, DiscSide] = {}
    for n, (letter, title, identities) in enumerate(mentions):
        key = letter or n
        known = sides.get(key)
        if known is None:
            sides[key] = DiscSide(letter, title, identities)
        else:
            sides[key] = DiscSide(letter, max(known.title, title, key=lambda t: len(t or "")),
                                  known.identities | identities)
    return tuple(sides.values())


@lru_cache(maxsize=_CACHED)
def _trigrams(title: str) -> frozenset[str]:
    return trigrams_folded(normalize(title))


@lru_cache(maxsize=_CACHED)
def _numbers(title: str) -> frozenset[int]:
    return frozenset(_ROMAN[w] if w in _ROMAN else int(w) for w in fold(title).split() if w in _ROMAN or w.isdigit())


def titles_match(a: str | None, b: str | None, *, numbers: bool = True) -> bool:
    """Whether two titles name the same piece. Titles that each hold a number the other lacks
    ("no. 3" / "no. 5") do not, unless numbers is False."""
    x, y = _trigrams(a or ""), _trigrams(b or "")
    if not x or not y or len(x & y) < TITLE_OVERLAP * min(len(x), len(y)):
        return False
    if not numbers:
        return True
    p, q = _numbers(a), _numbers(b)
    return p <= q or q <= p


def match_sides(a: Sequence[DiscSide], b: Sequence[DiscSide]) -> str:
    """"join_titles" when both sides of a are the two sides of b, straight or crosswise, or the reason
    why not. Two sides with matrices are compared by them, all others by title."""
    if len(a) != 2 or len(b) != 2 or not all(s.title for s in (*a, *b)):
        return "not_comparable"

    def ways(fits: Callable[[DiscSide, DiscSide], bool]) -> int:
        return (fits(a[0], b[0]) and fits(a[1], b[1])) + (fits(a[0], b[1]) and fits(a[1], b[0]))

    def fits(x: DiscSide, y: DiscSide, numbers: bool = True) -> bool:
        if x.identities and y.identities:
            return bool(x.identities & y.identities)
        return titles_match(x.title, y.title, numbers=numbers)

    found = ways(fits)
    if found:
        return "join_titles" if found == 1 else "titles_fit_both_ways"
    if ways(lambda x, y: titles_match(x.title, y.title)):
        return "matrix_differs"
    if ways(lambda x, y: fits(x, y, numbers=False)):
        return "numbers_differ"
    if any(x.identities and y.identities and not x.identities & y.identities and titles_match(x.title, y.title)
           for x in a for y in b):
        return "matrix_differs"
    return "one_title" if any(fits(x, y) for x in a for y in b) else "titles_differ"


# ------------------------------------------------------------------ the entries of one disc

class Listed(NamedTuple):
    """An entry on a joined disc."""
    mention_id: int
    record_id: int
    letter: str | None
    title: str | None
    identities: frozenset[Identity]
    source: str


# These catalogue one side per entry, so the letters of a disc's entries tell its two sides apart.
SIDE_ENTRIES = frozenset({"dnb", "slub"})


class OnSide(NamedTuple):
    """An entry on a side it shares; the side is named after its lowest mention id."""
    mention_id: int
    side_id: int
    how: str        # "matrix": by its own recording or matrix; "title"


class _Side:
    """The units (one side of one record each) found to be one side of the disc."""

    def __init__(self, unit: Sequence[Listed]):
        self.mentions = list(unit)
        self.identities = frozenset().union(*(m.identities for m in unit))
        self.records = {m.record_id for m in unit}
        self.letters = {(m.source, m.letter) for m in unit if m.source in SIDE_ENTRIES and m.letter}

    def add(self, other: "_Side") -> None:
        self.mentions += other.mentions
        self.identities |= other.identities
        self.records |= other.records
        self.letters |= other.letters

    def matches(self, unit: "_Side") -> bool:
        """Whether a unit without a matrix belongs here: by title, but never beside its own record or beside
        the entry of the other side in a source with one entry per side."""
        if self.records & unit.records or any(
                source == other and letter != its for source, letter in unit.letters for other, its in self.letters):
            return False
        return any(
            titles_match(a.title, b.title) for a in unit.mentions for b in self.mentions)


def _bridges(unit: Sequence[Listed], others: Collection[Sequence[Listed]]) -> bool:
    """Whether a unit has the matrices of two lettered sides that another record keeps apart: its letter is
    wrong, or it lists the whole disc."""
    ids = frozenset().union(*(m.identities for m in unit))
    if len(unit) < 2:
        return False
    touched: dict[int, list[tuple[str, frozenset[Identity]]]] = {}
    for other in others:
        its = frozenset().union(*(m.identities for m in other))
        if other[0].record_id != unit[0].record_id and other[0].letter and its & ids:
            touched.setdefault(other[0].record_id, []).append((other[0].letter, its))
    return any(a != b and not x & y for sides in touched.values() for (a, x), (b, y) in combinations(sides, 2))


def shared_sides(mentions: Sequence[Listed]) -> list[OnSide]:
    """Which entries of one disc share a side, sorted by mention; entries alone on their side are left out.

    Entries of one record under one letter are one unit. Units with a common recording or matrix are one
    side; a unit without either joins the one side with a matching title. The letter alone joins nothing
    across records, because the sources letter the sides differently; within DNB and within SLUB, which write
    one entry per side, different letters keep two entries with a common subtitle apart. A unit that has the
    matrices of both sides of another record joins neither."""
    units: dict[object, list[Listed]] = {}
    for m in sorted(mentions, key=lambda m: m.mention_id):
        units.setdefault((m.record_id, m.letter) if m.letter else m.mention_id, []).append(m)

    sides: list[_Side] = []
    by_title: list[_Side] = []
    bridges: list[_Side] = []
    for entries in units.values():
        unit = _Side(entries)
        if _bridges(entries, units.values()):
            bridges.append(unit)
            continue
        if not unit.identities:
            by_title.append(unit)
            continue
        for side in [s for s in sides if s.identities & unit.identities]:
            unit.add(side)
            sides.remove(side)
        sides.append(unit)
    titled = {m.mention_id for unit in by_title for m in unit.mentions}
    for unit in by_title:
        found = [s for s in sides if s.matches(unit)]
        if len(found) == 1:
            found[0].add(unit)
        else:
            sides.append(unit)

    result = []
    for side in sides + bridges:
        if len(side.mentions) > 1:
            side_id = min(m.mention_id for m in side.mentions)
            result += [OnSide(m.mention_id, side_id, "title" if m.mention_id in titled else "matrix")
                       for m in side.mentions]
    return sorted(result)

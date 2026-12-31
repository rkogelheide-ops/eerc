"""Which side of one disc is which side of another, by matrix or by title (#254).

Pure functions for the disc merge (catalogue.disc_copies) and the disc page (catalogue.web.sides).
Spec: docs/superpowers/specs/2026-12-31-disc-sides-254.md, "The rule".
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache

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

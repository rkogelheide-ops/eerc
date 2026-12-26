"""Which title belongs to which matrix of a record with two of each (#278).

BnF and SBN list two matrices and two titles without saying which belong together. Other evidence decides:
the titles, or the names, that stand on each of the two matrices elsewhere. Without clear evidence the
answer is None and the pairing of the record stays. Spec: docs/superpowers/specs/2026-12-26-side-pairing-278.md.
"""

from collections.abc import Collection
from functools import lru_cache

from catalogue.works.text import fold, normalize, set_similarity, trigrams_folded

KEEP, SWAP = "keep", "swap"
ALIKE = 0.6       # two titles this similar are parts of one piece: titles cannot tell the sides apart
MATCH = 0.5       # at least one side must fit this well
LEAD = 0.3        # and the better pairing must lead by this much in total


@lru_cache(maxsize=2**16)
def _grams(title: str) -> frozenset[str]:
    return trigrams_folded(normalize(title))


def _best(title: str, others: Collection[str]) -> float:
    return max((set_similarity(_grams(title), _grams(o)) for o in others), default=0.0)


def alike(titles: tuple[str, str]) -> bool:
    """Whether the two titles are so similar that nothing can tell which side is which."""
    return set_similarity(_grams(titles[0]), _grams(titles[1])) >= ALIKE


def by_titles(titles: tuple[str, str], evidence: tuple[Collection[str], Collection[str]]) -> str | None:
    """titles[i]: our title on matrix i; evidence[i]: the titles that stand on matrix i elsewhere."""
    if alike(titles):
        return None
    keep = [_best(titles[i], evidence[i]) for i in (0, 1)]
    swap = [_best(titles[i], evidence[1 - i]) for i in (0, 1)]
    for answer, fits, others in ((KEEP, keep, swap), (SWAP, swap, keep)):
        if max(fits) >= MATCH and sum(fits) >= sum(others) + LEAD:
            return answer
    return None


def surname(name: str) -> str:
    """'Waldteufel, Émile' -> 'waldteufel'; a name without a comma is taken whole."""
    return fold(name.split(",")[0])


def name_words(name: str) -> set[str]:
    return set(fold(name).split())


def by_names(names: tuple[set[str], set[str]], evidence: tuple[set[str], set[str]]) -> str | None:
    """names[i]: our surnames (see surname()) on matrix i; evidence[i]: all name words on matrix i elsewhere.

    Only a surname on one of our sides that stands on exactly one of the matrices counts, and all of these
    must agree."""
    answers = set()
    for i in (0, 1):
        for name in names[i] - names[1 - i]:
            words = set(name.split())
            on = [bool(words) and words <= evidence[j] for j in (0, 1)]
            if on[0] != on[1]:
                answers.add(KEEP if on[i] else SWAP)
    return answers.pop() if len(answers) == 1 else None

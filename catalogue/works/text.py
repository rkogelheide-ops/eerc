"""Text normalisation for matching titles and composer names."""

import re
import unicodedata

from catalogue.clean import strip_for_matching

ARTICLES = frozenset("the a an der die das ein eine le la les l il lo i el un une".split())
_NON_ALNUM = re.compile(r"[^0-9a-z]+")
_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]")


def fold(s: str) -> str:
    """Lower case, accents and invisible characters stripped, ß -> ss, non-alphanumerics -> single space."""
    s = unicodedata.normalize("NFKD", strip_for_matching(s).casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return _NON_ALNUM.sub(" ", s).strip()


def normalize(s: str) -> str:
    """fold() plus a leading article dropped (when more words follow)."""
    words = fold(s).split()
    if len(words) > 1 and words[0] in ARTICLES:
        words = words[1:]
    return " ".join(words)


_ROLE_PREFIX = re.compile(r"^\s*[^\W\d_]+\.?:\s*(?=\S)")      # "hudba: B. Smetana"
# Lower-case words a GND "Surname, Forenames ..." form may hold: "Jean de", "da Crema", "père".
_NAME_PARTICLES = frozenset("van von de di da du del della der den le la y e zu z d' père fils padre".split())
_NO_FIRST = frozenset("der den le la y e".split())   # "Johann Strauss, der Erste" is a phrase
# "F.", "J.-P.", "K...", "Johann", "Jean-Pierre", "II.", "Sr."
_FORENAME = re.compile(r"(?:[^\W\d_]\.+-?)+|[^\W\d_a-z][\w'-]*\.?")


def _forenames(words: list[str]) -> bool:
    """Whether the words after "Surname," are forenames (and GND additions such as "Preußen, König")."""
    words = [w.strip(",;") for w in words]
    first = words[0]
    if not (_FORENAME.fullmatch(first) or (first in _NAME_PARTICLES and first not in _NO_FIRST)):
        return False
    return all(_FORENAME.fullmatch(w) or w in _NAME_PARTICLES for w in words if w)


def composer_key(name: str) -> str | None:
    """Normalised surname: 'Puccini, Giacomo', 'G. Puccini', 'Puccini' -> 'puccini'.

    "A, B" reads as "Surname, Forenames" only when B looks like forenames; otherwise B is a
    phrase after the name ("Johann Strauss, der Erste") and the key is the last word of A (#163).
    """
    name = _ROLE_PREFIX.sub("", _BRACKETS.sub(" ", name or ""))
    if "," in name:
        surname, rest = name.split(",", 1)
        words = rest.split()
        if words and not _forenames(words):
            surname = (fold(surname).split() or [""])[-1]
        key = fold(surname)
    else:
        words = fold(name).split()
        key = words[-1] if words else ""
    return key or None


def trigrams(s: str) -> frozenset[str]:
    """Padded word trigrams of fold(s), as pg_trgm builds them."""
    return trigrams_folded(fold(s))


def trigrams_folded(s: str) -> frozenset[str]:
    """trigrams() of a string that is already folded (normalize() output)."""
    grams = set()
    for word in s.split():
        padded = f"  {word} "
        grams.update(padded[i:i + 3] for i in range(len(padded) - 2))
    return frozenset(grams)


def trigram_similarity(a: str, b: str) -> float:
    """Share of common word trigrams, as pg_trgm's similarity() computes it."""
    ta, tb = trigrams(a), trigrams(b)
    return set_similarity(ta, tb)


def set_similarity(ta: frozenset[str], tb: frozenset[str]) -> float:
    """Jaccard share of two trigram sets."""
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)

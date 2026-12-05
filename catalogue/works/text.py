"""Text normalisation for matching titles and composer names."""

import re
import unicodedata

ARTICLES = frozenset("the a an der die das ein eine le la les l il lo i el un une".split())
_NON_ALNUM = re.compile(r"[^0-9a-z]+")
_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]")


def fold(s: str) -> str:
    """Lower case, accents stripped, ß -> ss, non-alphanumerics -> single space."""
    s = unicodedata.normalize("NFKD", s.casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return _NON_ALNUM.sub(" ", s).strip()


def normalize(s: str) -> str:
    """fold() plus a leading article dropped (when more words follow)."""
    words = fold(s).split()
    if len(words) > 1 and words[0] in ARTICLES:
        words = words[1:]
    return " ".join(words)


def composer_key(name: str) -> str | None:
    """Normalised surname: 'Puccini, Giacomo', 'G. Puccini', 'Puccini' -> 'puccini'."""
    name = _BRACKETS.sub(" ", name or "")
    if "," in name:
        key = fold(name.split(",", 1)[0])
    else:
        words = fold(name).split()
        key = words[-1] if words else ""
    return key or None


def _trigrams(s: str) -> set[str]:
    grams = set()
    for word in fold(s).split():
        padded = f"  {word} "
        grams.update(padded[i:i + 3] for i in range(len(padded) - 2))
    return grams


def trigram_similarity(a: str, b: str) -> float:
    """Share of common word trigrams, as pg_trgm's similarity() computes it."""
    ta, tb = _trigrams(a), _trigrams(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)

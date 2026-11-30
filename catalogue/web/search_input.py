"""Reading the one search field: label, matrix keys and catalogue number in the input."""

import re
from dataclasses import dataclass

from catalogue.matrix import FAMILIES, matrix_family, normalize_matrix

MAX_LENGTH = 200

# Short forms people type for a label, also used in /matrix/<label>/... slugs.
LABEL_ALIASES = {"gt": "G&T"}

# Without a label, the input is normalised once per family (plus Polydor for
# the Deutsche Grammophon series) and matched on any of the keys.
REPRESENTATIVE_LABELS = tuple(words[0] for _family, words in FAMILIES) + ("Polydor",)

MAX_NUMBER_TOKENS = 5
MAX_LABEL_TOKENS = 3
MIN_CATALOG_LENGTH = 3


@dataclass(frozen=True)
class ParsedQuery:
    text: str                      # the input, whitespace collapsed, at most MAX_LENGTH characters
    label: str | None              # label recognised at the start (aliases resolved)
    family: str | None             # matrix family of that label
    rest: str                      # the input after the label (the whole input without one)
    number_like: bool              # looks like a matrix or catalogue number
    matrix_keys: frozenset[str]    # MatrixKey.key values to match exactly
    catalog_norm: str | None       # normalised catalogue number to match exactly


def normalise_catalog(text: str) -> str:
    """Catalogue number reduced to lower-case letters and digits ("O-2181" -> "o2181")."""
    return re.sub(r"[^0-9a-z]", "", text.casefold())


def _label_word(token: str) -> bool:
    """A word that can continue a label name ("Voice", "Frères"), unlike a matrix
    prefix ("xxB", "WAX", "Cc"): letters only, at least four, not all upper case."""
    letters = token.replace("'", "").replace("’", "")
    return len(letters) >= 4 and letters.isalpha() and not letters.isupper()


def _label_prefix(tokens: list[str]) -> tuple[str | None, int]:
    """The label at the start of the input (aliases resolved) and its number of tokens.

    The label is made of 1-3 digit-free tokens and at least one token must remain.
    The shortest known label prefix is taken and extended by following label words
    while it stays a known label, so that "His Master's Voice" is one label but the
    matrix prefix in "Odeon xxB 8238" is not part of it.
    """
    limit = min(MAX_LABEL_TOKENS, len(tokens) - 1)

    def known(n: int) -> str | None:
        prefix = " ".join(tokens[:n])
        label = LABEL_ALIASES.get(prefix.casefold(), prefix)
        return label if matrix_family(label) != "generic" else None

    for n in range(1, limit + 1):
        if any(ch.isdigit() for ch in tokens[n - 1]):
            return None, 0
        label = known(n)
        if label:
            while n < limit and _label_word(tokens[n]) and known(n + 1):
                n += 1
                label = known(n)
            return label, n
    return None, 0


def parse_query(text: str | None) -> ParsedQuery:
    text = " ".join((text or "").split())[:MAX_LENGTH].strip()
    tokens = text.split()
    number_like = (any(ch.isdigit() for ch in text) and len(tokens) <= MAX_NUMBER_TOKENS)
    label, n = _label_prefix(tokens)
    rest = " ".join(tokens[n:])

    keys = []
    if number_like:
        if label:
            keys = [normalize_matrix(label, rest)]
        else:
            keys = [normalize_matrix(name, text) for name in REPRESENTATIVE_LABELS]
    catalog_norm = normalise_catalog(rest) if number_like else ""
    return ParsedQuery(
        text=text, label=label, family=matrix_family(label) if label else None, rest=rest,
        number_like=number_like, matrix_keys=frozenset(k.key for k in keys if k.number),
        catalog_norm=catalog_norm if len(catalog_norm) >= MIN_CATALOG_LENGTH else None)

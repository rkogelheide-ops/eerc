"""Reading the one search field: label, matrix keys and catalogue number in the input."""

from dataclasses import dataclass

from catalogue.catalog import CatalogKey, normalize_catalog
from catalogue.labels import LabelMatch, default_registry
from catalogue.matrix import FAMILIES, matrix_family
from catalogue.matrix_keys import derive_key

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
    # record_issue.catalog_key values to match exactly (label found in the registry)
    catalog_keys: frozenset[str] = frozenset()
    # record_issue.catalog_body values (no label, or a label known only by its matrix
    # family: then matched within that family). Like today's crude rule, a single disc
    # found this way is a direct jump.
    catalog_bodies: frozenset[str] = frozenset()
    # record_issue.catalog_body values shown as exact hits but never a reason to jump:
    # with a registry label, spellings of its family the registry does not know yet
    # ("Pathé Frères"); with an unknown word before the number, the number on any label.
    # They also stop a jump when they add a second disc.
    catalog_context: frozenset[str] = frozenset()


# Without a label the catalogue number is normalised under this scope; only the body is used.
ANY_LABEL = LabelMatch(None, None, None, "any")
# Catalogue numbers of families with their own rules (catalogue.catalog.FAMILY_PARSERS) are
# stored with family-parsed bodies ("GC 2-32607" -> "|2-32607|"); a number typed without a
# registry label is read under these too, so it meets them.
ANY_FAMILY_LABELS = (ANY_LABEL, LabelMatch(None, "gramophone", None, "any"))


# Letters a leading digit-free run must have to be read as an unknown label name
# ("Typic 1099") rather than catalogue series letters ("EG 1133", "Rxx 80789").
MIN_UNKNOWN_LABEL_LETTERS = 4


def _unknown_label(tokens: list[str]) -> int:
    """Number of leading digit-free tokens that look like an unknown label name, else 0."""
    n = 0
    while n < min(MAX_LABEL_TOKENS, len(tokens) - 1) and not any(ch.isdigit() for ch in tokens[n]):
        n += 1
    letters = sum(ch.isalpha() for t in tokens[:n] for ch in t)
    return n if letters >= MIN_UNKNOWN_LABEL_LETTERS else 0


def _long_enough(k: CatalogKey) -> bool:
    if k.number:
        return len(k.series + k.number + k.suffix) >= MIN_CATALOG_LENGTH
    return sum(ch.isalnum() for ch in k.text) >= MIN_CATALOG_LENGTH


# Words that may continue a label name after a known label ("His Master's Voice",
# "Pathé Frères"): the words of catalogue.matrix.FAMILIES plus a few common ones.
LABEL_WORDS = frozenset(
    {w for _family, words in FAMILIES for word in words for w in word.split()}
    | {"voice", "master's", "master’s", "frères", "freres", "records", "record"})


def _label_word(token: str) -> bool:
    """A word that can continue a label name, unlike a matrix prefix ("xxB") or an
    ordinary word ("Orchester")."""
    return token.casefold() in LABEL_WORDS


def _label_prefix(tokens: list[str]) -> tuple[str | None, int]:
    """The label at the start of the input (aliases resolved) and its number of tokens.

    The label is made of 1-3 digit-free tokens and at least one token must remain.
    The shortest known label prefix is taken and extended by following LABEL_WORDS
    while it stays a known label, so that "His Master's Voice" is one label but neither
    the matrix prefix in "Odeon xxB 8238" nor "Orchester" in "Odeon Orchester 1910" is.
    """
    limit = min(MAX_LABEL_TOKENS, len(tokens) - 1)

    def known(n: int) -> str | None:
        prefix = " ".join(tokens[:n])
        label = LABEL_ALIASES.get(prefix.casefold(), prefix)
        known_label = matrix_family(label) != "generic" or default_registry().resolve(label).label_id is not None
        return label if known_label else None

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


def _typed_key(label: str, text: str):
    """The matrix key of typed input, built like a stored mention's (no catalogue number)."""
    return derive_key(text, label=label, catalog_no=None, match=default_registry().resolve(label))


def parse_query(text: str | None) -> ParsedQuery:
    text = " ".join((text or "").split())[:MAX_LENGTH].strip()
    tokens = text.split()
    number_like = (any(ch.isdigit() for ch in text) and len(tokens) <= MAX_NUMBER_TOKENS)
    label, n = _label_prefix(tokens)
    rest = " ".join(tokens[n:])

    keys = []
    if number_like:
        if label:
            keys = [_typed_key(label, rest)]
        else:
            keys = [_typed_key(name, text) for name in REPRESENTATIVE_LABELS]
    family = matrix_family(label) if label else None
    family = family if family != "generic" else None
    catalog_keys, catalog_bodies, catalog_context = set(), set(), set()

    def found(match: LabelMatch, value: str) -> list[CatalogKey]:
        return [k for k in normalize_catalog(match, value) if _long_enough(k)]

    def any_bodies(value: str) -> set[str]:
        return {k.body for match in ANY_FAMILY_LABELS for k in found(match, value)}

    if number_like and label:
        match = default_registry().resolve(label)
        if match.label_id is not None:
            catalog_keys = {k.key for k in found(match, rest)}
            if family:
                catalog_context = any_bodies(rest)
        else:
            catalog_bodies = {k.body for k in found(match, rest)}
    elif number_like and (u := _unknown_label(tokens)):
        # An unknown label: its exact spelling (generic scope), and the number on any label.
        number = " ".join(tokens[u:])
        catalog_keys = {k.key for k in found(default_registry().resolve(" ".join(tokens[:u])), number)}
        catalog_context = any_bodies(number)
    elif number_like:
        catalog_bodies = any_bodies(rest)
    return ParsedQuery(
        text=text, label=label, family=family, rest=rest,
        number_like=number_like, matrix_keys=frozenset(k.key for k in keys if k.number),
        catalog_keys=frozenset(catalog_keys), catalog_bodies=frozenset(catalog_bodies),
        catalog_context=frozenset(catalog_context))

"""Matrix keys with the record's context (issue #104).

catalogue.matrix.normalize_matrix() reads one value with the rules of a label family.
derive_key() adds what the value alone cannot tell
(docs/superpowers/specs/2026-12-12-matrix-keys-design.md):

- Rule 1, own catalogue number: a value that is just the record's catalogue number
  (Discogs run-outs "3196-B" on Brunswick 3196) names the disc, not the recording. The
  next value of the side is used instead; if there is none, the mention gets no
  recording, like a record without a matrix number (owner's decision of 2026-12-04).
- Rule 2, scope: the label registry (catalogue/data/labels.csv) decides the namespace of
  a key, not the label text. "Victor", "victor" and "Victor (LC 0038)" are one label and
  share one scope "label:14"; a sub-label without a family shares its parent's scope;
  a registry label with a matrix family uses that family's rules and scope.

Every caller that builds a key for a mention or for a typed search uses derive_key(), so
stored and searched keys always agree.
"""

import re
import unicodedata
from collections.abc import Sequence

from catalogue.labels import LabelMatch, Registry
from catalogue.matrix import NORMALIZER_VERSION, MatrixKey, normalize_matrix, raw_label_scope


# Letters a source prints before the catalogue number in a run-out ("D16358B" on Victor
# 16358). Empty until confirmed on a sample with the owner (plan Task 7).
CATNO_PREFIX_LETTERS: frozenset[str] = frozenset()

# Side tokens after a catalogue number: a letter may be glued ("3196B"), a digit only
# after a separator ("87044. 1"), because a glued digit continues the number.
SIDE_LETTERS = ("a", "b")
SIDE_DIGITS = ("1", "2")
# A catalogue number counts only with at least this many digits: "No. 15b." on a
# catalogue number "15" is too weak a sign.
MIN_CATNO_DIGITS = 3


def _groups(text: str) -> list[str]:
    """Runs of letters and digits, case-folded and NFKC-folded ("ᴮ" -> "b")."""
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())


def is_catalog_number(value: str, catalog_no: str | None) -> bool:
    """Whether a matrix value is the record's own catalogue number, optionally followed
    by a side token (see SIDE_LETTERS)."""
    number = "".join(_groups(catalog_no or ""))
    if sum(c.isdigit() for c in number) < MIN_CATNO_DIGITS:
        return False
    groups = _groups(value)
    joined = "".join(groups)
    if not joined:
        return False
    bodies = {number}
    if joined[0].isdigit():
        # Series letters are often printed only on the label ("G.C.-7-52002" vs "7-52002").
        bodies.add(number.lstrip("abcdefghijklmnopqrstuvwxyz"))
    bodies |= {letter + body for letter in CATNO_PREFIX_LETTERS for body in set(bodies)}
    if joined in bodies:
        return True
    if joined[-1] in SIDE_LETTERS and joined[:-1] in bodies:
        return True
    return len(groups) >= 2 and groups[-1] in SIDE_DIGITS and "".join(groups[:-1]) in bodies


def matrix_normalizer_version(registry: Registry) -> str:
    """Rules version plus the label list: a labels.csv change can move keys, so it is a
    new version (as for catalogue keys, catalogue.catalog.catalog_normalizer_version)."""
    return f"{NORMALIZER_VERSION}.{registry.digest[:8]}"


def matrix_scope(match: LabelMatch, label: str | None) -> tuple[str, str]:
    """(family, scope) of a key for a label as the registry resolved it."""
    if match.label_id is not None:
        if match.family:
            return match.family, match.family
        return "generic", f"label:{match.parent_id or match.label_id}"
    if match.scope is None:
        # Placeholder or no label: keep the raw text as scope, so numbers without a
        # known label never join across labels.
        return "generic", raw_label_scope(label)
    if match.family:
        return match.family, match.family
    return "generic", match.scope


def derive_key(raw: str, *, label: str | None, catalog_no: str | None, match: LabelMatch,
               variants: Sequence[str] = ()) -> MatrixKey:
    """The key of a mention's matrix value (see top of file). MatrixKey.raw is the value
    the key was built from: a variant when raw is the catalogue number."""
    family, scope = matrix_scope(match, label)
    for value in (raw, *variants):
        if is_catalog_number(value, catalog_no):
            continue
        k = normalize_matrix(label, value, family=family, scope=scope)
        if value == raw or k.linkable:
            return k
    return MatrixKey(family=family, raw=raw, scope=scope, not_matrix=True)

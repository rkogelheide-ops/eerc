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
- Rule 3, combined values: a Discogs run-out often holds matrix, catalogue number and
  marks in one string ("7-52002 GT A8346"). If the whole value does not parse, the marks
  and the catalogue number are removed; if what is left is one matrix, it is the key,
  marked uncertain. Anything less clear keeps its raw key (docs/catalogue-matrix-notes.md,
  "Combined values").

Every caller that builds a key for a mention or for a typed search uses derive_key(), so
stored and searched keys always agree.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import replace

from catalogue.catalog import is_gramophone_catalog_shape
from catalogue.labels import LabelMatch, Registry
from catalogue.matrix import LINDSTROM_SHAPE, NORMALIZER_VERSION, MatrixKey, normalize_matrix, raw_label_scope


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


# Rule 3: parts of a combined value that are not the matrix.
# "Side A:", "Side A - ", "side B 2554"; a side token glued to the matrix ("Side A5941") stays,
# its letter may be the matrix prefix.
SIDE_PREFIX = re.compile(r"^\s*side\s+\w{1,2}(?:\s*:|\s+-|\s+(?=\d))", re.IGNORECASE)
MARKS = re.compile(
    r"[▽✲*~☆△▲Δ]"
    r"|\bmade\s+in\s+\w+"
    r"|\bmech(?:an)?\.?\s*copt\.?\s*\d{4}",
    re.IGNORECASE)
# A matrix found in a combined value needs at least this many digits.
MIN_MATRIX_DIGITS = 3


def _found(k: MatrixKey) -> bool:
    return sum(c.isdigit() for c in k.number) >= MIN_MATRIX_DIGITS


def split_combined(raw: str, *, label: str | None, catalog_no: str | None, family: str,
                   scope: str) -> MatrixKey | None:
    """The one matrix in a combined value (rule 3), or None if it is not clear.

    Only a value that had marks or a catalogue-number token removed counts as combined
    ("T. M 52462" is one unparsed matrix and stays raw). With several numbers left, only
    a reading of the whole rest counts ("7903 ½ GR 8"). With one, the number is read
    with the letters-only tokens right before it, which may be its prefix ("A 8346"), or
    alone if it has its own letters ("A8346" after an engineer mark "GT"); if letters
    after it would change the key ("A 8346 AG", "1630 b"), the value stays raw."""
    text = MARKS.sub(" ", SIDE_PREFIX.sub(" ", unicodedata.normalize("NFC", raw)))
    all_tokens = text.split()
    tokens = [t for t in all_tokens if not is_catalog_number(t, catalog_no)
              and not (family == "gramophone" and is_gramophone_catalog_shape(t))]
    if not tokens or (len(tokens) == len(all_tokens) and text == raw):
        return None
    with_digits = [i for i, t in enumerate(tokens) if any(c.isdigit() for c in t)]
    if not with_digits:
        return None
    whole = normalize_matrix(label, " ".join(tokens), family=family, scope=scope)
    if len(with_digits) > 1 or whole.family == "dg":
        # Several numbers: only a reading of all of them ("7903 ½ GR 8"); DG's letter
        # series after the number belongs to the matrix.
        return replace(whole, raw=raw, uncertain=True) if _found(whole) else None
    i = start = with_digits[0]
    while start > 0 and tokens[start - 1].replace(".", "").isalpha():
        start -= 1
    alone = normalize_matrix(label, " ".join(tokens[start:i + 1]) if tokens[i][0].isdigit() else tokens[i],
                             family=family, scope=scope)
    if not _found(alone):
        return None
    if _found(whole) and whole.key != alone.key:
        # Letters around the number may be a suffix ("1630 b") or a mark ("A 8346 AG"):
        # not clear, so the value keeps its raw key.
        return None
    return replace(alone, raw=raw, uncertain=True)


# SQL expression (mention alias "m") for the registry label ID of a stored mention's label:
# the record_issue row of the same label text. It carries what the import resolved, including
# the Discogs label ID, which the mention row itself does not keep.
MENTION_LABEL_ID_SQL = (
    "(select ri.label_id from record_issue ri where ri.source_record_id = m.source_record_id"
    " and ri.label_raw is not distinct from m.label order by ri.position limit 1)")


def stored_match(registry: Registry, label: str | None, label_id: int | None) -> LabelMatch:
    """The registry match of a stored mention: by its record_issue label ID if there is one
    (and the registry still has it), else by the label text."""
    if label_id is not None and label_id in registry.labels:
        return registry.match_id(label_id)
    return registry.resolve(label)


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


# Registry label IDs (catalogue/data/labels.csv) where the Lindström shape does not apply:
# 89 Jumbo-Record (LC 0401) and 159 Jumbola-Record (LC 0402). Measured on the local database
# on 2026-12-12: titles agree in 182 of 202 joins (90 %) for the shape rule overall, but most
# of the disagreements are on these two labels; Zwarg's lists also keep `xBe 1-249` ("Berlin:
# Jumbola") apart from the `Be` series. Owner decision 2026-12-12: their values keep the
# scope `label:<id>` (docs/catalogue-matrix-notes.md, "Matrix series across labels"). Sub-labels
# count through their parent (LabelMatch.parent_id).
LINDSTROM_SHAPE_EXCLUDED_LABEL_IDS = frozenset({89, 159})


def derive_key(raw: str, *, label: str | None, catalog_no: str | None, match: LabelMatch,
               variants: Sequence[str] = ()) -> MatrixKey:
    """The key of a mention's matrix value (see top of file). MatrixKey.raw is the value
    the key was built from: a variant when raw is the catalogue number."""
    family, scope = matrix_scope(match, label)
    shape_applies = not ({match.label_id, match.parent_id} & LINDSTROM_SHAPE_EXCLUDED_LABEL_IDS)
    for value in (raw, *variants):
        if is_catalog_number(value, catalog_no) or (family == "gramophone" and is_gramophone_catalog_shape(value)):
            # Rule 1, and its Gramophone extension: a value with the shape of a Gramophone
            # catalogue number ("4-32247", "32-1235", "G.C.-9-13979") names a disc or a
            # side, also when it is not the record's own number (#131). Build-14 key dump:
            # 12,349 such values; 1,097 of the one-digit-category ones and 190 of the
            # two-digit ones appear in another record's catalogue field (86 % and 82 %
            # with the same title), and a run-out "32-1232 / Cc 18857" sets the number
            # next to the real matrix (review in #186). The import keeps them as
            # catalogue numbers of kind "matrix_field" (catalogue.importers.derive).
            continue
        v_family, v_scope, shaped = family, scope, False
        if shape_applies and family != "lindstrom" and LINDSTROM_SHAPE.match(unicodedata.normalize("NFC", value).strip()):
            # Size code x/xx/xxx + series is Lindström whatever the label says (see
            # LINDSTROM_SHAPE); the label is not one of his, so a person checks it.
            v_family, v_scope, shaped = "lindstrom", "lindstrom", True
        k = normalize_matrix(label, value, family=v_family, scope=v_scope)
        if not k.number and k.linkable:
            k = split_combined(value, label=label, catalog_no=catalog_no, family=v_family, scope=v_scope) or k
        if shaped and k.family == "lindstrom":
            k = replace(k, uncertain=True)
        if value == raw or k.linkable:
            return k
    return MatrixKey(family=family, raw=raw, scope=scope, not_matrix=True)

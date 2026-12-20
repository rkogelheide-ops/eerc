# catalogue/catalog.py - normalise catalogue numbers of shellac discs
#
# What is a catalogue number?
#   The number a label printed on a disc and in its catalogues to sell it
#   ("HMV DB 2747", "Odeon O-11756"). Together with the label it identifies a
#   published disc (an issue). The matrix identifies a recording (one side);
#   the catalogue number identifies the disc that carries the sides.
#
# Why a key?
#   Sources write the same number differently: "E. G. 1133", "E.G.1133" and
#   "EG 1133" are one HMV disc, "170.076" and "170076" one Odeon disc.
#   normalize_catalog() splits a raw value into parts and builds a key that
#   is equal for these spellings, like catalogue/matrix.py does for matrices.
#
# Why not just letters and digits?
#   Because some characters carry meaning that is not researched yet. Leading
#   zeros ("052308") encode size or category at Gramophone, suffix letters
#   ("14042-F") a different series at US Columbia. A wrong merge is worse than
#   a missed one, so such parts are kept, and only family rules backed by
#   evidence (catalogue/catalog_evidence.py) may drop them.
#
# The label is a mandatory part of the key: a number without a label never
# matches ("Typic 1099" exists on about 50 labels). The scope comes from the
# label registry (catalogue/labels.py): "label:<id>", "generic:<cleaned
# name>" for unknown labels, or None for placeholders, which give no key.
#
# General rules (spec "Catalogue-number normalisation", all families):
#   1. NFC, "_" as separator, whitespace collapsed.
#   2. Placeholders ("none", "o. Nr.", "-", "[ohne Nummer]") -> no key.
#   3. Round brackets around the whole value are wrapping; square brackets
#      mean the cataloguer supplied it: parsed, but uncertain.
#   4. A bracketed qualifier at the end ("19714 (2m)", DNB) goes to the field
#      `qualifier`, not into the key. Its meaning is a research item.
#   5. Series letters: dots, spaces and hyphens inside and after them are
#      dropped, letters upper-cased ("E. G. 1133" -> EG 1133).
#   6. Thousands separators: a dot before exactly three digits; a space
#      between a 1-3 digit group and a 3-digit group when the value has no
#      other digits ("48 687" -> 48687).
#   7. Leading zeros are kept ("052308" != "52308").
#   8. "a/b" with two numbers of equal length -> two keys of kind "side"
#      (Odéon "111495/111496"); any other "/" -> raw key, uncertain.
#   9. One trailing letter after a hyphen or space is the suffix, kept as
#      written ("14042-F").
#  10. Anything else -> raw fallback key ("scope|raw:<value>"), uncertain.
#      It only matches the identical spelling, which is safe.
#
# Family rules (only for labels of that matrix family; the general rules
# still apply to everything they do not read):
#   Gramophone (#186, spec 2026-12-20-keys-gramophone-design.md; counts from
#   the build-14 key dump, Gramophone family, review in #186):
#   G1. "GC", "G.C.", "G. C." before the number repeat the label name
#       "Gramophone Concert Record" and are dropped ("GC-52332" = "52332";
#       4,004 values).
#   G2. Category-hyphen numbers ("2-32607", "GC 2-52696", "X 2-20513",
#       "32-4824"): the Gramophone Company's numbering, a 1-2 digit category
#       before the number, kept as "<category>-<number>" (11,971 values).
#   G3. "GC" with six digits and no hyphen ("GC 232595") is the same number
#       without its hyphen: 203 of 439 such values have the hyphen form on
#       another record, 191 of them with the same title (about 6 real
#       mismatches, 3 %; baseline agreement of shared catalogue keys 80.9 %).
#   Leading zeros stay ("GC 052332" != "2-52332", general rule 7).
#   G4. Labels outside the registry that name the Gramophone & Typewriter company
#       ("G&T" in SBN, "The Gramophone and Typewriter Ltd." in Discogs) key their
#       numbers in the scope of Gramophone (label 7), so the discs merge with their
#       copies (#184): 9 of 39 SBN "G&T" issues have a label-7 copy in another
#       source, 8 of them with the same title. Only the key's scope changes; the
#       search reads labels outside the registry by key body, family-wide.
#
# Version: CATALOG_RULES_VERSION counts rule changes; the label registry's
# digest is part of the stored version too, so a changed labels.csv is a new
# version. 2: Gramophone family rules.

import re
import unicodedata
from dataclasses import dataclass

from catalogue.labels import LabelMatch, Registry
from catalogue.matrix import THOUSANDS_DOT

CATALOG_RULES_VERSION = "2"

PLACEHOLDER = re.compile(
    r"^\[?\s*(?:none|o\.?\s*nr\.?|ohne\s+nummer|s\.?\s*n\.?|n/?a|-+|\?+)\s*\]?$", re.IGNORECASE)

# A qualifier in round brackets at the end, after the value ("19714 (2m)").
QUALIFIER = re.compile(r"^(?P<value>.*\S)\s*\((?P<qualifier>[^()]+)\)$")

# Space as thousands separator, only in a value with exactly these two digit groups.
SPACE_THOUSANDS = re.compile(r"^(?P<pre>\D*?)(?P<a>\d{1,3}) (?P<b>\d{3})(?P<post>\D*)$")

LETTER = r"[^\W\d_]"
# Series (letters with dots, spaces or hyphens between them), separators, the digits,
# then optionally one letter after a hyphen or space.
GENERAL = re.compile(
    rf"^(?P<series>{LETTER}(?:[\s.\-]*{LETTER})*)?[\s.\-]*(?P<number>\d+)(?:[\s\-]+(?P<suffix>{LETTER}))?$")

# Gramophone family (rules G1-G3 above).
GC_PREFIX = re.compile(r"^G\.?\s*C\.?[\s.\-]*(?=\d)", re.IGNORECASE)
GRAMOPHONE_CATEGORY = re.compile(
    rf"^(?P<series>{LETTER}{{1,2}})?[\s.\-]*(?P<category>\d{{1,2}})\s*-\s*(?P<number>\d{{3,6}})"
    rf"(?:[\s\-]+(?P<suffix>{LETTER}))?$")
GC_SIX_DIGITS = re.compile(r"^(?P<category>[1-9])(?P<number>\d{5})$")
# A whole value with the shape of a Gramophone catalogue number, as it appears in matrix
# fields ("4-32247", "G.C.-9-13979", "32-1235"): an optional GC prefix, a 1-2 digit
# category, a hyphen and 4-6 digits. A matrix with a take ("12849-3") has its long number
# first, so it never has this shape.
GRAMOPHONE_CATALOG_SHAPE = re.compile(
    r"^(?:G\.?\s*C\.?[\s.\-]*)?\d{1,2}\s*-\s*\d{4,6}(?:[\s\-]?[^\W\d_])?$", re.IGNORECASE)

# Two numbers separated by "/", the second optionally without the first's series.
SLASH = re.compile(r"^(?P<a>[^/]*\d)\s*/\s*(?P<b>[^/]*\d)$")


@dataclass(frozen=True)
class CatalogKey:
    scope: str
    family: str | None
    raw: str
    series: str = ""
    number: str = ""
    suffix: str = ""
    qualifier: str = ""
    kind: str = "disc"          # "disc", or "side" for one number of an "a/b" pair
    uncertain: bool = False
    text: str = ""              # cleaned value, used by the raw fallback

    @property
    def body(self) -> str:
        """The key without the label scope (search without a recognised label)."""
        if not self.number:
            return f"raw:{self.text}"
        return f"{self.series}|{self.number}|{self.suffix}"

    @property
    def key(self) -> str:
        return f"{self.scope}|{self.body}"


def catalog_normalizer_version(registry: Registry) -> str:
    """Rules version plus the label list: every labels.csv change is a new version."""
    return f"{CATALOG_RULES_VERSION}.{registry.digest[:8]}"


def _parse(text: str) -> tuple[str, str, str] | None:
    """(series, number, suffix) of a value in the general pattern, else None."""
    m = GENERAL.match(text)
    if not m:
        return None
    series = re.sub(r"[\s.\-]", "", m.group("series") or "").upper()
    return series, m.group("number"), m.group("suffix") or ""


def is_gramophone_catalog_shape(value: str | None) -> bool:
    """Whether a value has the shape of a Gramophone catalogue number (GRAMOPHONE_CATALOG_SHAPE)."""
    return bool(value) and bool(GRAMOPHONE_CATALOG_SHAPE.match(" ".join(value.split())))


def _parse_gramophone(text: str) -> tuple[str, str, str] | None:
    """(series, number, suffix) by the Gramophone family rules, else None."""
    gc = GC_PREFIX.match(text)
    rest = text[gc.end():] if gc else text
    m = GRAMOPHONE_CATEGORY.match(rest)
    if m:
        series = (m.group("series") or "").upper()
        return series, f"{m.group('category')}-{m.group('number')}", m.group("suffix") or ""
    if not gc:
        return None
    six = GC_SIX_DIGITS.match(rest)
    if six:
        return "", f"{six.group('category')}-{six.group('number')}", ""
    return _parse(rest)


FAMILY_PARSERS = {"gramophone": _parse_gramophone}

# Rule G4: generic scopes of the Gramophone & Typewriter company -> Gramophone (label 7).
GRAMOPHONE_AND_TYPEWRITER = re.compile(r"^generic:(?:the )?(?:g&t|gramophone (?:and|&) typewriter\b.*)$")
GRAMOPHONE_SCOPE = "label:7"


def _key_scope(label: LabelMatch) -> str:
    if label.family == "gramophone" and label.label_id is None and GRAMOPHONE_AND_TYPEWRITER.match(label.scope):
        return GRAMOPHONE_SCOPE
    return label.scope


def normalize_catalog(label: LabelMatch, raw: str | None) -> list[CatalogKey]:
    """The keys of one raw catalogue number under a resolved label (see top of file)."""
    if label.scope is None or raw is None:
        return []
    text = " ".join(unicodedata.normalize("NFC", raw).replace("_", " ").split())
    if not text or PLACEHOLDER.match(text):
        return []
    uncertain = False
    if len(text) > 2 and text[0] == "(" and text[-1] == ")":
        text = text[1:-1].strip()
    elif len(text) > 2 and text[0] == "[" and text[-1] == "]":
        text, uncertain = text[1:-1].strip(), True
    qualifier = ""
    q = QUALIFIER.match(text)
    if q:
        text, qualifier = q.group("value"), q.group("qualifier").strip()
    text = THOUSANDS_DOT.sub("", text)
    s = SPACE_THOUSANDS.match(text)
    if s:
        text = f"{s.group('pre')}{s.group('a')}{s.group('b')}{s.group('post')}"

    def key(parsed, kind="disc", unc=uncertain) -> CatalogKey:
        series, number, suffix = parsed or ("", "", "")
        return CatalogKey(_key_scope(label), label.family, raw, series, number, suffix, qualifier, kind,
                          unc or parsed is None, text)

    family_parse = FAMILY_PARSERS.get(label.family)
    if family_parse and "/" not in text:
        parsed = family_parse(text)
        if parsed:
            return [key(parsed)]
    if "/" in text:
        pair = SLASH.match(text)
        a = _parse(pair.group("a").strip()) if pair else None
        b = _parse(pair.group("b").strip()) if pair else None
        if a and b and len(a[1]) == len(b[1]) and not a[2] and not b[2] and (not b[0] or b[0] == a[0]):
            return [key(a, "side"), key((a[0], b[1], ""), "side")]
        return [key(None)]
    return [key(_parse(text))]

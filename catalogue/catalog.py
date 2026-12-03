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
# Version: CATALOG_RULES_VERSION counts rule changes; the label registry's
# digest is part of the stored version too, so a changed labels.csv makes
# every record stale for the job `catalog-keys`.

import re
import unicodedata
from dataclasses import dataclass

from catalogue.labels import LabelMatch, Registry
from catalogue.matrix import THOUSANDS_DOT

CATALOG_RULES_VERSION = "1"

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
        return CatalogKey(label.scope, label.family, raw, series, number, suffix, qualifier, kind,
                          unc or parsed is None, text)

    if "/" in text:
        pair = SLASH.match(text)
        a = _parse(pair.group("a").strip()) if pair else None
        b = _parse(pair.group("b").strip()) if pair else None
        if a and b and len(a[1]) == len(b[1]) and not a[2] and not b[2] and (not b[0] or b[0] == a[0]):
            return [key(a, "side"), key((a[0], b[1], ""), "side")]
        return [key(None)]
    return [key(_parse(text))]

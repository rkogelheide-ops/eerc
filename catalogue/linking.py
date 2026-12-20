"""Linking rules (data model design, section 8), as pure functions.

All mentions of one recording are evaluated together, so the result does not
depend on import order: one anchor is chosen deterministically, and every
other mention is confirmed if its title is similar to the anchor's.

A mention whose matrix key comes from a label without a researched numbering
rule (uncertain key) needs a second source: it is confirmed only if its title
matches the anchor's and the anchor comes from a different source. The anchor
itself, with an uncertain key, is confirmed only if a mention of another source
matches its title.
"""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from catalogue.clean import strip_for_matching

TITLE_THRESHOLD: float = 0.15  # from 70 owner-judged pairs: "different" <= 0.133, all from 0.142 "same"

NON_ALNUM = re.compile(r"[^0-9a-z]+")


def normalise_title(text: str | None) -> str:
    """NFKD, without accents and invisible characters, casefolded, non-alphanumerics as single spaces."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", strip_for_matching(text))
    plain = "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()
    return NON_ALNUM.sub(" ", plain).strip()


def _trigrams(text: str) -> set[str]:
    grams = set()
    for word in normalise_title(text).split():
        padded = f"  {word} "          # pg_trgm: two spaces before, one after each word
        grams.update(padded[i:i + 3] for i in range(len(padded) - 2))
    return grams


def title_similarity(a: str | None, b: str | None) -> float:
    """Trigram Jaccard; release titles "A-side / B-side" are compared part by part."""
    best = 0.0
    for part_a in (a or "").split(" / "):
        ga = _trigrams(part_a)
        if not ga:
            continue
        for part_b in (b or "").split(" / "):
            gb = _trigrams(part_b)
            if gb:
                best = max(best, len(ga & gb) / len(ga | gb))
    return best


@dataclass(frozen=True)
class LinkInput:
    mention_id: int
    source_record_id: int
    source_id: int
    holding: bool
    title: str | None
    uncertain: bool
    withdrawn: bool
    hand_confirmed: bool


@dataclass(frozen=True)
class LinkResult:
    status: str
    method: str
    confidence: Decimal


MANUAL = LinkResult("confirmed", "manual", Decimal("1.00"))
UNCERTAIN = LinkResult("candidate", "matrix_uncertain", Decimal("0.40"))
UNCERTAIN_CONFIRMED = LinkResult("confirmed", "matrix_uncertain+title", Decimal("0.80"))
CONFIRMED = LinkResult("confirmed", "matrix_exact+title", Decimal("0.95"))
CANDIDATE = LinkResult("candidate", "matrix_exact", Decimal("0.70"))


def choose_anchor(mentions: list[LinkInput]) -> LinkInput | None:
    """Hand-confirmed first, then holding sources, then any; ties by lowest record id."""
    eligible = [m for m in mentions if not m.withdrawn]
    if not eligible:
        return None
    return min(eligible, key=lambda m: (not m.hand_confirmed, not m.holding, m.source_record_id, m.mention_id))


def evaluate_recording(mentions: list[LinkInput], threshold: float = TITLE_THRESHOLD) -> dict[int, LinkResult]:
    anchor = choose_anchor(mentions)

    def matches_anchor(m: LinkInput) -> bool:
        return title_similarity(m.title, anchor.title) >= threshold

    def uncertain_result(m: LinkInput) -> LinkResult:
        if anchor is None:
            return UNCERTAIN
        if m.mention_id == anchor.mention_id:
            supported = any(o.mention_id != m.mention_id and not o.withdrawn and o.source_id != m.source_id
                            and matches_anchor(o) for o in mentions)
        else:
            supported = m.source_id != anchor.source_id and matches_anchor(m)
        return UNCERTAIN_CONFIRMED if supported else UNCERTAIN

    results = {}
    for m in mentions:
        if m.hand_confirmed:
            results[m.mention_id] = MANUAL
        elif m.uncertain:
            results[m.mention_id] = uncertain_result(m)
        elif anchor is not None and (m.mention_id == anchor.mention_id or matches_anchor(m)):
            results[m.mention_id] = CONFIRMED
        else:
            results[m.mention_id] = CANDIDATE
    return results

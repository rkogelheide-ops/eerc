"""Match the segments of one side title to works (pure; no database access).

With composer keys (from the side's authoring credits) only that composer's works are
candidates: an equal normalised title wins (composer_exact), else the most similar title
above FUZZY_THRESHOLD (composer_fuzzy); when only the parent ("aus \"Tosca\"") matches,
the parent is linked (parent_only). Without a composer only a long title that names
exactly one work links (title_only). Recall over precision: every link is stored as a
candidate; the confidence and method tell how it was found.

title_kind: 'translation' when the matched work title is a translation or only the side's
translation part matched; 'contained_in' for a fantasy / potpourri / selection on a work;
else 'original'.
"""

from collections import defaultdict
from typing import Iterable

from catalogue.works.model import TitleSegment, WorkMatch
from catalogue.works.text import normalize, set_similarity, trigrams

FUZZY_THRESHOLD = 0.6
TITLE_ONLY_MIN_WORDS = 3
TITLE_ONLY_MIN_CHARS = 15
EXACT, PARENT, TITLE_ONLY = 0.9, 0.5, 0.4
CONTAINED_FORMS = frozenset({"fantasie", "potpourri", "selection"})
_SIDES = {"a": 0, "1": 0, "side 1": 0, "seite 1": 0, "b": 1, "2": 1, "side 2": 1, "seite 2": 1}


class WorkIndex:
    """Work titles by normalised title and by composer key, with trigram sets for fuzzy matching."""

    def __init__(self):
        self.by_title: dict[str, list[tuple[int, str]]] = defaultdict(list)        # norm -> (work, kind)
        self.by_composer: dict[str, list[tuple[int, str, str, frozenset]]] = defaultdict(list)
        self.parents: dict[int, int] = {}

    @classmethod
    def from_rows(cls, titles: Iterable[tuple[int, str, str, str | None]], parents: dict[int, int]) -> "WorkIndex":
        """titles: (work_id, normalized title, kind, composer_key); parents: work -> part_of parent."""
        index = cls()
        for work_id, norm, kind, key in titles:
            index.by_title[norm].append((work_id, kind))
            if key:
                index.by_composer[key].append((work_id, norm, kind, trigrams(norm)))
        index.parents = dict(parents)
        return index


def _side_index(side: str | None) -> int | None:
    return _SIDES.get(side.strip().casefold()) if side else None


def _kind(work_kind: str, from_translation: bool) -> str:
    return "translation" if from_translation or work_kind == "translation" else "original"


def _composer_match(texts: list[tuple[str, bool]], keys: set[str], index: WorkIndex):
    """Best matches among the composers' works: list of (work, text, kind, method, confidence)."""
    candidates = [c for key in sorted(keys) for c in index.by_composer.get(key, ())]
    if not candidates:
        return []
    for text, from_translation in texts:                       # exact, main title first
        norm = normalize(text)
        hits = {w: k for w, n, k, _ in candidates if n == norm}
        if hits:
            return [(w, text, _kind(k, from_translation), "composer_exact", EXACT) for w, k in sorted(hits.items())]
    best: dict[int, tuple[float, str, str]] = {}
    for text, from_translation in texts:
        grams = trigrams(text)
        for w, n, k, g in candidates:
            sim = set_similarity(grams, g)
            if sim >= FUZZY_THRESHOLD and sim > best.get(w, (0.0,))[0]:
                best[w] = (sim, text, _kind(k, from_translation))
    if not best:
        return []
    top = max(s for s, _, _ in best.values())
    return [(w, t, k, "composer_fuzzy", round(s, 2)) for w, (s, t, k) in sorted(best.items()) if s == top]


def _title_only(texts: list[tuple[str, bool]], index: WorkIndex):
    for text, from_translation in texts:
        norm = normalize(text)
        if len(norm.split()) < TITLE_ONLY_MIN_WORDS and len(norm) < TITLE_ONLY_MIN_CHARS:
            continue
        works = {w: k for w, k in index.by_title.get(norm, ())}
        if len(works) == 1:
            [(w, k)] = works.items()
            return [(w, text, _kind(k, from_translation), "title_only", TITLE_ONLY)]
    return []


def _match_segment(seg: TitleSegment, keys: set[str], index: WorkIndex):
    texts = [(seg.title, False)] + [(t, True) for t in seg.translations]
    if keys:
        found = _composer_match(texts, keys, index)
        if not found and seg.parent:
            found = [(w, t, k, "parent_only", PARENT)
                     for w, t, k, _, _ in _composer_match([(seg.parent, False)], keys, index)]
        return found
    return _title_only(texts, index)


def select_segments(segments: list[TitleSegment], side: str | None) -> tuple[list[TitleSegment], bool]:
    """The segments that describe this side, and whether the side is uncertain.

    A title covering several sides is narrowed to the known side ('A'/'1' -> first,
    'B'/'2' -> second); without a usable side value all segments count, marked uncertain.
    """
    many = len(segments) > 1 and any(s.side is not None for s in segments)
    known = _side_index(side) if many else None
    if known is not None and any(s.side == known for s in segments):
        return [s for s in segments if s.side == known], False
    return segments, many


def match(segments: list[TitleSegment], composer_keys: set[str], index: WorkIndex,
          side: str | None) -> list[WorkMatch]:
    """Work matches of one side; one per work, the most confident one."""
    segments, uncertain = select_segments(segments, side)
    result: dict[int, WorkMatch] = {}
    for seg in segments:
        for work_id, text, kind, method, confidence in _match_segment(seg, composer_keys, index):
            if seg.form in CONTAINED_FORMS:
                kind = "contained_in"
            m = WorkMatch(work_id, text, kind, method, confidence, uncertain)
            if work_id not in result or confidence > result[work_id].confidence:
                result[work_id] = m
    return list(result.values())

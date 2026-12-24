"""Match a side (title segments + composer keys) against CCE pieces.

A match needs the title (equal after normalize(), or trigram similarity >= 0.8) and at
least one shared surname. Title agreement without a shared surname is reported as
title-only and never counted as gain (design, anti-goals).
"""

from collections import defaultdict
from dataclasses import dataclass, field

from catalogue.cce.pieces import Piece
from catalogue.works.model import TitleSegment
from catalogue.works.text import normalize, set_similarity, trigrams_folded

SIMILARITY = 0.8


@dataclass
class MatchResult:
    pieces: list[Piece] = field(default_factory=list)
    title_only: list[Piece] = field(default_factory=list)


def clear(pieces: list[Piece], composer_keys: set[str]) -> bool:
    """True when the found pieces name one work: a single piece, or pieces with one title that all
    carry a composer of the side ("Berlin" and "Berlin, Snyder" registrations of one song)."""
    if len(pieces) <= 1:
        return bool(pieces)
    shared = set(composer_keys).intersection(*(p.surnames for p in pieces))
    return len({normalize(p.title) for p in pieces}) == 1 and bool(shared)


class CceIndex:
    def __init__(self):
        self.by_title: dict[str, list[Piece]] = defaultdict(list)
        # fuzzy candidates per (surname, first two letters of the title): common surnames have
        # thousands of pieces, and a title at similarity >= 0.8 nearly always starts the same way
        self.by_surname: dict[tuple[str, str], list[tuple[Piece, str]]] = defaultdict(list)

    @classmethod
    def from_pieces(cls, pieces: list[Piece]) -> "CceIndex":
        idx = cls()
        for p in pieces:
            title = p.key.split("|", 1)[0]
            idx.by_title[title].append(p)
            for s in p.surnames:
                idx.by_surname[(s, title[:2])].append((p, title))
        return idx

    def match(self, segments: list[TitleSegment], composer_keys: set[str]) -> MatchResult:
        titles = []
        for s in segments:
            titles += [s.title, *s.translations] + ([s.parent] if s.parent else [])
        found: dict[str, Piece] = {}
        title_only: dict[str, Piece] = {}
        for t in titles:
            norm = normalize(t or "")
            if not norm:
                continue
            for p in self.by_title.get(norm, ()):
                (found if p.surnames & composer_keys else title_only)[p.key] = p
            grams = trigrams_folded(norm)
            for k in composer_keys:
                for p, title in self.by_surname.get((k, norm[:2]), ()):
                    if p.key not in found and set_similarity(grams, trigrams_folded(title)) >= SIMILARITY:
                        found[p.key] = p
        return MatchResult(list(found.values()), [p for k, p in title_only.items() if k not in found])

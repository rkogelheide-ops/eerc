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


class CceIndex:
    def __init__(self):
        self.by_title: dict[str, list[Piece]] = defaultdict(list)
        self.by_surname: dict[str, list[tuple[Piece, str, frozenset[str]]]] = defaultdict(list)

    @classmethod
    def from_pieces(cls, pieces: list[Piece]) -> "CceIndex":
        idx = cls()
        for p in pieces:
            title = p.key.split("|", 1)[0]
            idx.by_title[title].append(p)
            grams = trigrams_folded(title)
            for s in p.surnames:
                idx.by_surname[s].append((p, title, grams))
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
                for p, title, pgrams in self.by_surname.get(k, ()):
                    if p.key not in found and set_similarity(grams, pgrams) >= SIMILARITY:
                        found[p.key] = p
        return MatchResult(list(found.values()), [p for k, p in title_only.items() if k not in found])

"""One work per recording or disc side: the rule (issues #365 and #381, build step B5d; no database access).

Spec: docs/superpowers/specs/2026-12-26-recording-works-365.md (approved by the owner 2026-12-26).

The entries of one recording describe one piece, but B3 picks a work for each of them alone. decide()
takes the entries of a recording with exactly one work each and says which of them move to the work of
another entry. An entry moves when

- both name the same piece: alike titles ('title'), alike matched segments ('segment'), or the same
  composer and genre with the same opus or key ('numbers'), and no number contradicts;
- the composers fit: one side has none, or they share one. All authoring credits of the entries
  count, placeholders ("überliefert") do not;
- the other work ranks higher: a properly matched authority work, then a composer, then the composer
  most entries credit, then more entries, higher confidence, the part before the whole.

An authority work is left only for one of its parts, or, when found by title only, for a work of the
composer the other entry credits. The moved links are evidence for nothing (#237).
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import NamedTuple

from catalogue.works.clustering import GENERIC_TITLES
from catalogue.works.signals import EMPTY, Signals, contradicts, text_signals
from catalogue.works.text import normalize, set_similarity, trigrams_folded

ALIKE = 0.6                # trigram similarity of two titles that name the same piece
MIN_VARIANT_KEY = 5        # shorter composer keys must be equal ("bach", "back")
WEAK_METHODS = frozenset({"title_only", "parent_only"})
CACHE = 200_000
# Composer keys that name nobody: "überliefert", "Volkslied", "unbekannter Urheber", "Musik: ...".
PLACEHOLDER_KEYS = frozenset(
    "uberliefert volkslied traditional trad anonym anonymous anonimo anonyme unbekannt unknown unkown"
    " populaire popolare volksweise song music musik urheber komponist".split())


@dataclass(frozen=True)
class Entry:
    """A confirmed mention of the recording with its one work link."""
    mention_id: int
    title: str
    segment: str                               # the part of the title that was matched to the work
    work_id: int
    method: str
    confidence: float
    composers: frozenset[str]                  # composer keys of all its authoring credits
    rejected: frozenset[int] = frozenset()     # works a hand decision rejected for it


@dataclass(frozen=True)
class Work:
    id: int
    title: str
    composer_key: str | None
    authority: bool
    links: int                                 # entries in the whole catalogue
    ancestors: tuple[int, ...] = ()
    signals: Signals = EMPTY                   # its own and its ancestors'


class Move(NamedTuple):
    mention_id: int
    from_work: int
    to_work: int
    how: str                                   # title | segment | numbers
    evidence_mention: int
    weak: bool              # every entry staying on the target was matched to it without the composer


class Held(NamedTuple):
    mention_id: int
    reason: str                                # composer | ambiguous | authority


class _Candidate(NamedTuple):
    work: Work
    how: str
    entry: Entry
    fits: bool


_norm = lru_cache(CACHE)(normalize)
_signals = lru_cache(CACHE)(text_signals)


@lru_cache(CACHE)
def _grams(title: str) -> frozenset[str]:
    return trigrams_folded(_norm(title))


def _alike(a: str, b: str) -> bool:
    return set_similarity(_grams(a), _grams(b)) >= ALIKE


def _near(a: str, b: str) -> bool:
    """Equal, or one letter added, dropped or changed."""
    if a == b:
        return True
    if min(len(a), len(b)) < MIN_VARIANT_KEY or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:]


def _share(a: frozenset[str], b: frozenset[str]) -> bool:
    return any(_near(x, y) for x in a for y in b)


def _credited(entry: Entry) -> frozenset[str]:
    return entry.composers - PLACEHOLDER_KEYS


def _composer(work: Work) -> frozenset[str]:
    return frozenset({work.composer_key} if work.composer_key else ()) - PLACEHOLDER_KEYS


def _same_numbers(a: Signals, b: Signals) -> bool:
    """The same genre and the same opus, or the same key with the same number or none."""
    return bool(a.genres & b.genres and (a.catalogue & b.catalogue or (
        a.keys & b.keys and (a.members & b.members or not (a.members or b.members)))))


def _same_piece(x: Entry, y: Entry, xwork: Work, ywork: Work) -> str | None:
    """How the two titles name the same piece; None if they do not."""
    a, b = _signals(x.title), _signals(y.title)
    if contradicts(a, b):
        return None
    if _alike(x.title, y.title):
        return "title"
    if _norm(x.segment) not in GENERIC_TITLES and _alike(x.segment, y.segment):
        return "segment"
    if _same_numbers(a, b) and _share(_credited(x) | _composer(xwork), _credited(y) | _composer(ywork)):
        return "numbers"
    return None


def _carries_numbers(title: str, work: Work) -> bool:
    """The authority work itself has the title's opus, or its key and genre: its link may be wrong."""
    a, b = _signals(title), work.signals
    return not work.authority or (not contradicts(a, b) and bool(
        a.catalogue & b.catalogue or (a.keys & b.keys and a.genres & b.genres)))


def _generic(work: Work) -> bool:
    return _norm(work.title) in GENERIC_TITLES


def _known_composers(x: Entry, own: Work) -> frozenset[str]:
    """Its credits and its work's composer, unless that work was only guessed from the title."""
    return _credited(x) | (_composer(own) if x.method not in WEAK_METHODS else frozenset())


def _candidate(x: Entry, own: Work, target: Work, there: list[Entry]) -> _Candidate | None:
    """The target as a candidate for x, with the first of its entries that names the same piece and whose
    composers fit, or else the first that names the same piece."""
    if target.authority and all(y.method == "title_only" for y in there):
        return None
    if not target.authority and _generic(target) and not _generic(own):
        return None
    misfit = None
    for y in there:
        how = _same_piece(x, y, own, target)
        if how is None or how == "numbers" and not _carries_numbers(x.title, target):
            continue
        mine, its = _known_composers(x, own), _composer(target)
        if not mine or not its or _share(mine, its) or _share(mine, _credited(y)):
            return _Candidate(target, how, y, True)
        misfit = misfit or _Candidate(target, how, y, False)
    return misfit


def _may_leave(x: Entry, own: Work, target: Work) -> bool:
    """A local work can always be left, an authority work for its part or a credited composer."""
    if not own.authority or own.id in target.ancestors:
        return True
    a, b = _composer(own), _composer(target)
    return not target.authority and x.method == "title_only" and bool(a) and bool(b) and not _share(a, b)


def decide(entries: Sequence[Entry], works: Mapping[int, Work]) -> tuple[list[Move], list[Held]]:
    """The moves of one recording and the entries held back, both by mention."""
    entries = sorted(entries, key=lambda x: x.mention_id)
    on: dict[int, list[Entry]] = defaultdict(list)
    for x in entries:
        on[x.work_id].append(x)
    if len(on) < 2:
        return [], []

    def rank(work_id: int) -> tuple:
        work, there = works[work_id], on[work_id]
        composer = _composer(work)
        return (not (work.authority and any(x.method not in WEAK_METHODS for x in there)), not composer,
                -sum(_share(composer, _credited(x)) for x in entries), -len(there), -work.links,
                -max(x.confidence for x in there), -len(work.ancestors), work_id)

    order = sorted(on, key=rank)
    moves: dict[int, tuple[Entry, _Candidate]] = {}
    held: list[Held] = []
    for x in entries:
        own = works[x.work_id]
        found = [(place, c) for place, t in enumerate(order) if t != own.id and t not in x.rejected
                 and (c := _candidate(x, own, works[t], on[t])) is not None]
        better = [c for place, c in found if c.fits and place < order.index(own.id)]
        if not better:
            if any(not c.fits for _, c in found):
                held.append(Held(x.mention_id, "composer"))
            continue
        best = better[0]
        composer = _composer(best.work)
        # an entry without a composer between works of two different ones
        if not (_credited(x) | _composer(own)) and composer and any(
                _composer(c.work) and not _share(_composer(c.work), composer)
                and not any(_share(_credited(y), composer) for y in on[c.work.id]) for _, c in found):
            held.append(Held(x.mention_id, "ambiguous"))
        elif not _may_leave(x, own, best.work):
            held.append(Held(x.mention_id, "authority"))
        else:
            moves[x.mention_id] = (x, best)

    out = []
    for x, best in moves.values():
        target = best.work.id
        # a target all of whose entries move is followed; a target always ranks higher, so this ends
        while all(y.mention_id in moves for y in on[target]):
            target = moves[on[target][0].mention_id][1].work.id
        if target in x.rejected:
            continue
        weak = all(y.method in WEAK_METHODS for y in on[target] if y.mention_id not in moves)
        out.append(Move(x.mention_id, x.work_id, target, best.how, best.entry.mention_id, weak))
    return out, held


def split(entries: Sequence[Entry], targets: Mapping[int, int]) -> bool:
    """Whether two entries with alike titles are on different works after the moves (mention -> work)."""
    placed = [(x.title, targets.get(x.mention_id, x.work_id)) for x in entries]
    return any(v != u and _alike(a, b) for i, (a, v) in enumerate(placed) for b, u in placed[i + 1:])

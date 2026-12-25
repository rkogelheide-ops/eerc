"""Match the segments of one side title to works (pure; no database access).

With composer keys (from the side's authoring credits) only that composer's works are
candidates: an equal normalised title wins (composer_exact), else the most similar title
above FUZZY_THRESHOLD (composer_fuzzy); when only the parent ("aus \"Tosca\"") matches,
the parent is linked (parent_only). Without a composer only a long title that names
exactly one work links (title_only). Recall over precision: every link is stored as a
candidate; the confidence and method tell how it was found.

Parts before the whole (issue #105): when the matched work has parts (an opera, a
cycle) and the title names more than the work ("Rigoletto : La donna è mobile", "Arie :
aus \"Rigoletto\""), the rest of the title is looked up among the work's parts first:
equal title, a part title contained in it, or a similar one (parent_part). Only when no
part fits does the side stay on the whole work.

A quoted tail after a work with parts ("La bohème : \"Che gelida manina\"", parsed with the aria as
the parent) is searched among the parts too (#247).

Without a composer, a parent title still names a work when exactly one work of that title
has parts ("Rigoletto": Verdi's opera, not Liszt's paraphrase); its parts are searched
the same way. A bare title equal to such a work, or shared by several works of which
exactly one is a part of a larger work ("La donna è mobile"), links as title_only.

A composer key that names no anchor work at all is compared with the anchor composer keys
one letter apart ("moszowski" -> "moszkowski") and without a leading particle ("de falla" ->
"falla"); only an equal title links then
(composer_variant).

Without composer keys, a side that credits the composer person of a work in any role (the
composer at the piano, issue #121) links to that work on an equal title (composer_person).

title_kind: 'translation' when the matched work title is a translation or only the side's
translation part matched; 'contained_in' for a fantasy / potpourri / selection on a work;
else 'original'.
"""

import re
from collections import Counter, OrderedDict, defaultdict
from itertools import chain
from typing import Iterable

from catalogue.sides import normalise_side
from catalogue.works.clustering import GENERIC_TITLES
from catalogue.works.model import TitleSegment, WorkMatch
from catalogue.works.signals import EMPTY, Signals, contradicts, text_signals, work_signals
from catalogue.works.text import fold, normalize, set_similarity, trigrams, trigrams_folded

FUZZY_THRESHOLD = 0.6
PART_FUZZY_THRESHOLD = 0.5  # among one work's parts only, so a looser bar than over all works
TITLE_ONLY_MIN_WORDS = 3
TITLE_ONLY_MIN_CHARS = 15
EXACT, PARENT, TITLE_ONLY = 0.9, 0.5, 0.4
PERSON = 0.7               # equal title of a work whose composer the side credits in another role (#121)
PART_EXACT, PART_CONTAINED, VARIANT = 0.85, 0.75, 0.8
MIN_VARIANT_KEY = 5        # shorter keys ("bach"/"back") are too often other names
PARTICLES = frozenset("de di da du del della von van le la".split())   # dropped from a key that names no composer
GRAM_CACHE = 20_000        # composers whose trigram index is kept in memory (LRU)
PART_CACHE = 5_000         # works whose part titles (with trigrams) are kept in memory (LRU)
MAX_DEPTH = 4              # part_of levels searched below a work (opera > act > number)
MIN_PARTS_BARE = 3         # a bare title without composer names a work with at least this many parts
MAX_WORKS = 3              # a title naming more works of one composer is ambiguous ("Ouvertüre")
# Movement and number designations ("1. Satz", "Nr. 2", "Teil 3") are no work titles of their
# own: as GND variants they linked sides of other works (sample 2026-12-05).
_DESIGNATION = re.compile(r"^(?:(?:\d+|[ivx]+) )?(?:satz|teil|akt|aufzug|szene|bild|nr|no|part|movement|scene|act)"
                          r"(?: (?:\d+|[ivx]+))?$|^(?:\d+|[ivx]+)$")
_QUOTED = re.compile(r"[\"“„«»]\s*([^\"“”„«»]+?)\s*[\"“”«»]")
# A movement titled only by its tempo ("Allegro") is named by a side only when the rest of
# the text is movement numbering ("1. Satz: Allegro"), not after another name ("Rondo -
# Allegro": GND may lack the rondo, the first movement is not it). Sample 2026-12-11, KV 525.
TEMPO_WORDS = frozenset(
    "allegro allegretto andante andantino adagio adagietto largo larghetto lento grave presto prestissimo"
    " vivace moderato maestoso sostenuto molto assai non troppo ma con brio moto".split())
NUMBERING_WORDS = frozenset(
    "satz teil part movement mvt nr no first second third fourth fifth erster zweiter dritter vierter"
    " funfter i ii iii iv v vi vii viii".split())
_ROMAN = {r: str(i) for i, r in enumerate("i ii iii iv v vi vii viii ix x xi xii".split(), 1)}
CONTAINED_FORMS = frozenset({"fantasie", "potpourri", "selection"})


class WorkIndex:
    """Work titles by normalised title and by composer key; trigram sets for fuzzy matching
    are built per composer (and per work for its parts) on first use and kept in an LRU."""

    def __init__(self):
        self.by_title: dict[str, list[tuple[int, str]]] = defaultdict(list)        # norm -> (work, kind)
        self.by_composer: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
        self.composer_of: dict[int, str] = {}
        self.person_of: dict[int, int] = {}                     # work -> composer person id
        self.parents: dict[int, int] = {}
        self.children: dict[int, list[int]] = defaultdict(list)
        self.part_titles: dict[int, list[tuple[str, str]]] = defaultdict(list)    # part -> (norm, kind)
        self._grams: OrderedDict[str, "_ComposerGrams"] = OrderedDict()
        self._parts: OrderedDict[int, list[tuple[int, str, str, frozenset[str]]]] = OrderedDict()
        self._deletions: dict[str, set[str]] | None = None
        self.work_info: dict[int, tuple[str | None, str | None, str | None]] = {}   # work -> (catalogue_no, work_type, title)
        self._titles: dict[int, list[str]] = defaultdict(list)          # work -> all normalised titles
        self._own: dict[int, Signals] = {}
        self._signals: dict[int, Signals] = {}
        self._numbered: dict[int, int | None] = {}

    def own_signals(self, work_id: int) -> Signals:
        """What the work's own titles, catalogue number and type say (no ancestors)."""
        found = self._own.get(work_id)
        if found is None:
            catalogue_no, work_type, title = self.work_info.get(work_id, (None, None, None))
            # the original-case title first: normalised titles lose "D 845", "K. 466"
            titles = ([title] if title else []) + self._titles.get(work_id, [])
            found = self._own[work_id] = work_signals(titles, catalogue_no, work_type)
        return found

    def signals(self, work_id: int) -> Signals:
        """Own signals merged with the ancestors' (a movement inherits its opus and genre), cached."""
        found = self._signals.get(work_id)
        if found is None:
            found = self.own_signals(work_id)
            for ancestor in self.ancestors(work_id):
                found = found.merged(self.own_signals(ancestor))
            self._signals[work_id] = found
        return found

    def numbered_set(self, work_id: int) -> int | None:
        """The parent when the work has a member number and the parent has at least 2 parts with one."""
        if work_id not in self._numbered:
            parent, found = self.parents.get(work_id), None
            if parent is not None and self.own_signals(work_id).members:
                if sum(1 for c in self.children[parent] if self.own_signals(c).members) >= 2:
                    found = parent
            self._numbered[work_id] = found
        return self._numbered[work_id]

    def composer_grams(self, key: str) -> "_ComposerGrams":
        """The trigram index of one composer's titles."""
        found = self._grams.get(key)
        if found is None:
            if len(self._grams) >= GRAM_CACHE:          # least recently used goes
                self._grams.popitem(last=False)
            found = self._grams[key] = _ComposerGrams(self.by_composer.get(key, ()))
        else:
            self._grams.move_to_end(key)
        return found

    def has_parts(self, work_id: int) -> bool:
        return work_id in self.children

    def ancestors(self, work_id: int) -> set[int]:
        found, current = set(), work_id
        for _ in range(MAX_DEPTH):
            current = self.parents.get(current)
            if current is None or current in found or current == work_id:
                break
            found.add(current)
        return found

    def parts_of(self, work_id: int) -> list[tuple[int, str, str, frozenset[str]]]:
        """(part, normalised title, kind, trigrams) of every title of the work's parts, all levels."""
        found = self._parts.get(work_id)
        if found is not None:
            self._parts.move_to_end(work_id)
            return found
        found, seen, level = [], {work_id}, [work_id]
        for _ in range(MAX_DEPTH):
            level = [c for w in level for c in self.children.get(w, ()) if c not in seen]
            seen.update(level)
            found.extend((c, norm, kind, trigrams_folded(_numbered(norm)))
                         for c in level for norm, kind in self.part_titles[c])
            if not level:
                break
        if len(self._parts) >= PART_CACHE:
            self._parts.popitem(last=False)
        self._parts[work_id] = found
        return found

    def variant_keys(self, key: str) -> set[str]:
        """Anchor composer keys one edit (letter added, dropped or changed) away from key."""
        if len(key) < MIN_VARIANT_KEY:
            return set()
        if self._deletions is None:
            self._deletions = defaultdict(set)
            for k in self.by_composer:
                if len(k) >= MIN_VARIANT_KEY - 1:
                    for d in _deletions(k):
                        self._deletions[d].add(k)
        return {k for d in _deletions(key) for k in self._deletions.get(d, ())
                if k != key and len(k) >= MIN_VARIANT_KEY}

    @classmethod
    def from_rows(cls, titles: Iterable[tuple[int, str, str, str | None]], parents: dict[int, int],
                  composer_persons: dict[int, int] | None = None,
                  work_info: dict[int, tuple[str | None, str | None, str | None]] | None = None) -> "WorkIndex":
        """titles: (work_id, normalized title, kind, composer_key); parents: work -> part_of parent;
        work_info: work -> (catalogue_no, work_type, title)."""
        index = cls()
        index.work_info = dict(work_info or {})
        index.parents = dict(parents)
        index.person_of = dict(composer_persons or {})
        for child, parent in index.parents.items():
            index.children[parent].append(child)
        for work_id, norm, kind, key in titles:
            if not norm or _DESIGNATION.match(norm):
                continue
            index.by_title[norm].append((work_id, kind))
            index._titles[work_id].append(norm)
            if key:
                index.by_composer[key].append((work_id, norm, kind))
                index.composer_of[work_id] = key
            if work_id in index.parents:
                index.part_titles[work_id].append((norm, kind))
        return index


def _deletions(key: str) -> set[str]:
    """key itself and key with one letter dropped: two keys one edit apart share one of these."""
    return {key} | {key[:i] + key[i + 1:] for i in range(len(key))}


class _ComposerGrams:
    """Inverted trigram index over one composer's titles: trigram -> title positions."""

    def __init__(self, titles: Iterable[tuple[int, str, str]]):
        self.entries: list[tuple[int, str, int]] = []           # (work, kind, trigram count)
        self.postings: dict[str, list[int]] = defaultdict(list)
        for work_id, norm, kind in titles:
            grams = trigrams_folded(norm)
            for g in grams:
                self.postings[g].append(len(self.entries))
            self.entries.append((work_id, kind, len(grams)))

    def similar(self, grams: frozenset[str], threshold: float) -> list[tuple[float, int, str]]:
        """(Jaccard similarity, work, kind) of the titles at or above threshold."""
        shared = Counter(chain.from_iterable(self.postings[g] for g in grams if g in self.postings))
        size, out = len(grams), []
        for i, common in shared.items():
            work_id, kind, other = self.entries[i]
            sim = common / (size + other - common)
            if sim >= threshold:
                out.append((sim, work_id, kind))
        return out


def _side_index(side: str | None) -> int | None:
    return {"A": 0, "B": 1}.get(normalise_side(side))


def side_for_matching(side: str | None, uncertain: bool) -> str | None:
    """The side value matching may use: a side marked uncertain (order only) counts as no side."""
    return None if uncertain else side


def _kind(work_kind: str, from_translation: bool) -> str:
    return "translation" if from_translation or work_kind == "translation" else "original"


def _composer_match(texts: list[tuple[str, bool]], keys: set[str], index: WorkIndex, side: Signals | None = None):
    """Best matches among the composers' works: list of (work, text, kind, method, confidence).

    side: what the side's titles say (opus, key, genre, member number); None leaves the contradiction
    filter off. composer_fuzzy drops works that contradict it; composer_exact only narrows several hits.
    """
    if not any(key in index.by_composer for key in keys):
        return _variant_match(texts, keys, index)
    for text, from_translation in texts:                       # exact, main title first
        hits = {w: k for w, k in index.by_title.get(normalize(text), ()) if index.composer_of.get(w) in keys}
        if side is not None and len(hits) > 1:      # "Pastorale": the sonata or the symphony
            hits = {w: k for w, k in hits.items() if not contradicts(side, index.signals(w))} or hits
        if len(hits) > MAX_WORKS:
            return []
        if hits:
            return [(w, text, _kind(k, from_translation), "composer_exact", EXACT) for w, k in sorted(hits.items())]
    best: dict[int, tuple[float, str, str]] = {}
    for text, from_translation in texts:
        grams = trigrams(text)
        if not grams:
            continue
        for key in sorted(keys):
            for sim, w, k in index.composer_grams(key).similar(grams, FUZZY_THRESHOLD):
                if sim > best.get(w, (0.0,))[0]:
                    best[w] = (sim, text, _kind(k, from_translation))
    if side is not None:
        dropped = {w: v for w, v in best.items() if _contradicts_side(side, w, index)}
        best = {w: v for w, v in best.items() if w not in dropped}
        if not best:
            return _numbered_set_match(dropped, side, index)
    if not best:
        return []
    top = max(s for s, _, _ in best.values())
    found = [(w, t, k, "composer_fuzzy", round(s, 2)) for w, (s, t, k) in sorted(best.items()) if s == top]
    return found if len(found) <= MAX_WORKS else []


def _contradicts_side(side: Signals, work_id: int, index: WorkIndex) -> bool:
    """The work cannot be what the side names; a numbered member of a set counts when the side names no number."""
    return contradicts(side, index.signals(work_id)) or (not side.members and index.numbered_set(work_id) is not None)


def _numbered_set_match(dropped: dict[int, tuple[float, str, str]], side: Signals, index: WorkIndex):
    """Every dropped candidate is a numbered member of one set and the side names no number: the set, weakly."""
    if side.members or not dropped:
        return []
    sets = {index.numbered_set(w) for w in dropped}
    if len(sets) != 1 or None in sets:
        return []
    _, (_, text, kind) = max(dropped.items(), key=lambda item: (item[1][0], -item[0]))
    return [(sets.pop(), text, kind, "parent_only", PARENT)]


def _variant_match(texts: list[tuple[str, bool]], keys: set[str], index: WorkIndex):
    """Equal title among the works of composer keys spelled one letter differently."""
    variants = set().union(*(index.variant_keys(k) for k in keys)) if keys else set()
    # "de falla" -> "falla": authority keys keep particles inconsistently (#163)
    variants |= {rest for k in keys for first, _, rest in [k.partition(" ")]
                 if first in PARTICLES and rest in index.by_composer}
    if not variants:
        return []
    for text, from_translation in texts:
        hits = {w: k for w, k in index.by_title.get(normalize(text), ()) if index.composer_of.get(w) in variants}
        if len(hits) > MAX_WORKS:
            return []
        if hits:
            return [(w, text, _kind(k, from_translation), "composer_variant", VARIANT) for w, k in sorted(hits.items())]
    return []


def _pieces(texts: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
    """The texts and the quoted phrases inside them ('Canzone d. Herzogs "La donna é mobile"')."""
    out = []
    for text, from_translation in texts:
        out.append((text, from_translation))
        out.extend((q, from_translation) for q in _QUOTED.findall(text))
    return out


def _numbered(norm: str) -> str:
    """Roman numerals as digits ("vorspiel zum i akt" -> "vorspiel zum 1 akt")."""
    return " ".join(_ROMAN.get(w, w) for w in norm.split())


def _numbers(norm: str) -> set[str]:
    return {w for w in norm.split() if w.isdigit()}


def _find_part(work_id: int, texts: list[tuple[str, bool]], index: WorkIndex):
    """The parts of work_id the texts name: [(part, text, kind, 'parent_part', confidence)]."""
    parts = index.parts_of(work_id)
    if not parts or not texts:
        return []
    exact: dict[int, tuple[str, str]] = {}
    contained: dict[int, tuple[int, str, str]] = {}
    similar: dict[int, tuple[float, str, str]] = {}
    for text, _ in _pieces(texts):
        norm = normalize(text)
        if not norm:
            continue
        numbered = _numbered(norm)
        padded, grams, numbers = f" {norm} ", trigrams_folded(numbered), _numbers(numbered)
        words = set(fold(text).split())
        for part, title, kind, title_grams in parts:
            title_words = set(title.split())
            if title_words <= TEMPO_WORDS:            # a tempo-only movement title: see TEMPO_WORDS
                if title_words <= words and all(w in TEMPO_WORDS or w in NUMBERING_WORDS or w.isdigit()
                                                for w in words):
                    exact.setdefault(part, (text, kind))
                continue
            if title == norm:
                exact.setdefault(part, (text, kind))
            elif " " in title and f" {title} " in padded:
                if len(title) > contained.get(part, (0,))[0]:
                    contained[part] = (len(title), text, kind)
            else:
                title_numbers = _numbers(_numbered(title))
                if numbers and title_numbers and not numbers & title_numbers:
                    continue                          # "1. Akt" is not "3. Akt"
                sim = set_similarity(grams, title_grams)
                if sim >= PART_FUZZY_THRESHOLD and sim > similar.get(part, (0.0,))[0]:
                    similar[part] = (sim, text, kind)
    if exact:
        found = {p: (t, k, PART_EXACT) for p, (t, k) in exact.items()}
    elif contained:
        longest = max(n for n, _, _ in contained.values())
        found = {p: (t, k, PART_CONTAINED) for p, (n, t, k) in contained.items() if n == longest}
    elif similar:
        top = max(s for s, _, _ in similar.values())
        found = {p: (t, k, round(min(s, PART_CONTAINED), 2)) for p, (s, t, k) in similar.items() if s == top}
    else:
        return []
    # A part and its own sub-part both named: keep the deeper one.
    above = set().union(*(index.ancestors(p) for p in found))
    found = {p: v for p, v in found.items() if p not in above}
    if len(found) > MAX_WORKS:
        return []
    return [(p, t, _kind(k, False), "parent_part", c) for p, (t, k, c) in sorted(found.items())]


def _with_parts(found, texts: list[tuple[str, bool]], index: WorkIndex):
    """Replace a matched work that has parts by the parts the other texts name."""
    out = []
    for hit in found:
        work_id, text = hit[0], hit[1]
        parts = _find_part(work_id, [t for t in texts if t[0] != text], index) if index.has_parts(work_id) else []
        out.extend(parts or [hit])
    return out


def _large_work(text: str | None, index: WorkIndex, preferred_only: bool) -> int | None:
    """The one work of this title that has parts (an opera, a cycle); None if none or several.

    preferred_only: only the works' preferred titles count, and only works with MIN_PARTS_BARE
    parts. Used when nothing on the side says that the title names a larger work: a variant
    title ("Jalousie" for Janáček's "Žárlivost") is too often another piece.
    """
    if not text:
        return None
    norm = normalize(text)
    if norm in GENERIC_TITLES or set(norm.split()) <= TEMPO_WORDS:   # a form or tempo, not a named work
        return None
    works = {w for w, k in index.by_title.get(norm, ())
             if index.has_parts(w) and (k == "preferred" or not preferred_only)}
    if preferred_only:      # few parts: "Souvenir", "Le printemps" are too often other pieces (sample)
        works = {w for w in works if len(index.children[w]) >= MIN_PARTS_BARE}
    return works.pop() if len(works) == 1 else None


def _title_only(texts: list[tuple[str, bool]], index: WorkIndex):
    for text, from_translation in texts:
        norm = normalize(text)
        if len(norm.split()) < TITLE_ONLY_MIN_WORDS and len(norm) < TITLE_ONLY_MIN_CHARS:
            continue
        works = {w: k for w, k in index.by_title.get(norm, ())}
        if len(works) > 1:                    # several works: the one that is a part of a larger work
            works = {w: k for w, k in works.items() if w in index.parents}
        if len(works) == 1:
            [(w, k)] = works.items()
            return [(w, text, _kind(k, from_translation), "title_only", TITLE_ONLY)]
    return []


def _match_without_composer(seg: TitleSegment, texts: list[tuple[str, bool]], index: WorkIndex):
    parent_text = seg.parent or (seg.title if seg.translations else None)
    large = _large_work(parent_text, index, preferred_only=seg.parent is None)
    if large is not None:
        rest = texts if seg.parent else texts[1:]
        return _find_part(large, rest, index) or [(large, parent_text, "original", "parent_only", PARENT)]
    if seg.parent:     # "Opera : \"Aria\"": the title names the opera, the quoted parent its part (#247)
        large = _large_work(seg.title, index, preferred_only=False)
        if large is not None:
            found = _find_part(large, [(seg.parent, False)] + texts[1:], index)
            if found:
                return found
    found = _title_only(texts, index)
    if not found and not seg.parent:
        large = _large_work(seg.title, index, preferred_only=True)
        if large is not None:
            found = [(large, seg.title, "original", "title_only", TITLE_ONLY)]
    return found


def _person_match(texts: list[tuple[str, bool]], person_ids: frozenset[int], accompanist_ids: frozenset[int],
                  index: WorkIndex):
    """Equal title among the works whose composer person the side credits (in any role).

    A generic title ("Mattinata", "Humoreske") counts only for a person credited as accompanist
    (the composer at the piano): a performer playing someone else's "Humoreske" must not reach
    his own one.
    """
    for text, from_translation in texts:
        norm = normalize(text)
        allowed = accompanist_ids if norm in GENERIC_TITLES else person_ids
        hits = {w: k for w, k in index.by_title.get(norm, ()) if index.person_of.get(w) in allowed}
        if len(hits) > MAX_WORKS:
            return []
        if hits:
            return [(w, text, _kind(k, from_translation), "composer_person", PERSON) for w, k in sorted(hits.items())]
    return []


def _match_segment(seg: TitleSegment, keys: set[str], index: WorkIndex, person_ids: frozenset[int] = frozenset(),
                   accompanist_ids: frozenset[int] = frozenset(), side: Signals | None = None):
    texts = [(seg.title, False)] + [(t, True) for t in seg.translations]
    if not keys:
        found = (_with_parts(_person_match(texts, person_ids, accompanist_ids, index), texts, index)
                 if person_ids else [])
        return found or _match_without_composer(seg, texts, index)
    # "Opera : \"Aria\"" parses the quoted aria as the parent: search the opera's parts there too (#247).
    tail = [(seg.parent, False)] if seg.parent else []
    found = _with_parts(_composer_match(texts, keys, index, side), texts + tail, index)
    if not found and seg.parent:
        parents = _composer_match([(seg.parent, False)], keys, index, side)
        for work_id, text, kind, _, _ in parents:
            parts = _find_part(work_id, texts, index)
            found.extend(parts or [(work_id, text, kind, "parent_only", PARENT)])
    return found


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


def _side_signals(segments: list[TitleSegment], extra: Signals) -> Signals:
    """Signals of all texts of the side, the catalogue numbers the parser read, and the borrowed ones."""
    found = extra
    for seg in segments:
        for text in (seg.title, seg.parent, seg.catalogue_no, *seg.translations):
            found = found.merged(text_signals(text))
    return found


def match(segments: list[TitleSegment], composer_keys: set[str], index: WorkIndex,
          side: str | None, person_ids: frozenset[int] = frozenset(),
          accompanist_ids: frozenset[int] = frozenset(), *, extra: Signals = EMPTY,
          signals: bool = True) -> list[WorkMatch]:
    """Work matches of one side; one per work, the most confident one.

    extra: signals borrowed from elsewhere (the recording's other sides); counts with the side's own.
    signals: False leaves out the drop of contradicting links (#180), for tests only.
    """
    segments, uncertain = select_segments(segments, side)
    found = _side_signals(segments, extra) if signals else None
    result: dict[int, WorkMatch] = {}
    for seg in segments:
        for work_id, text, kind, method, confidence in _match_segment(seg, composer_keys, index, person_ids, accompanist_ids, found):
            if seg.form in CONTAINED_FORMS:
                kind = "contained_in"
            m = WorkMatch(work_id, text, kind, method, confidence, uncertain)
            if work_id not in result or confidence > result[work_id].confidence:
                result[work_id] = m
    return list(result.values())

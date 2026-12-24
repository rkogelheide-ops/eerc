"""Catalogue numbers, member numbers, keys and genres read from titles.

Pure functions, no database. Two titles that carry signals which exclude each other (op. 14 vs op. 22,
E major vs F minor, symphony vs sonata) cannot be the same work, however similar the words are.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from catalogue.works.text import fold


@dataclass(frozen=True)
class Signals:
    catalogue: frozenset[tuple[str, str]] = frozenset()   # (system, number): ("op", "14"), ("bwv", "534")
    members: frozenset[str] = frozenset()                  # number of a piece within a work: "9", "7"
    keys: frozenset[tuple[str, bool]] = frozenset()        # (pitch class in German spelling, major?)
    genres: frozenset[str] = frozenset()                   # "symphony", "sonata", ...

    def merged(self, other: "Signals") -> "Signals":
        return Signals(self.catalogue | other.catalogue, self.members | other.members,
                       self.keys | other.keys, self.genres | other.genres)


EMPTY = Signals()

# --- catalogue numbers -------------------------------------------------------------------------------------
# (system, pattern with the number in group 1, case-sensitive?) Single letters need their case or a dot.
_CATALOGUE_SPECS = [
    ("op", r"\bop(?:us)?\.?\s*(\d+)", False),
    ("kv", r"\bKV\.?\s*(\d+)", False),
    ("kv", r"\bK\.?\s*(\d{2,4})\b", True),
    ("bwv", r"\bBWV\.?\s*(\d+)", False),
    ("d", r"(?<!\b[Ii]n )\bD\.?\s*(\d{1,3})\b(?!\.?\s*(?i:satz|movement|mvt|teil))", True),
    ("hob", r"\bHob\.?\s*([IVX]+)\s*[:/]\s*(\d+)", False),
    ("b", r"\bB\.\s*(\d+)", True),
    ("rv", r"\bRV\.?\s*(\d+)", False),
    ("hwv", r"\bHWV\.?\s*(\d+)", False),
    ("wwv", r"\bWWV\.?\s*(\d+)", False),
    ("woo", r"\bWoO\.?\s*(\d+)", False),
    ("s", r"\bS\.\s*(\d+)", True),
    ("j", r"\bJ\.\s*(\d+)", True),
]
_CATALOGUE = [(system, re.compile(p, 0 if case else re.I)) for system, p, case in _CATALOGUE_SPECS]

# --- member numbers ----------------------------------------------------------------------------------------
_NUMBERED = re.compile(r"(?<![^\W\d_])(?:nr|no|n°|nummer|number)\.?\s*(\d+)", re.I)
_SERIES_BEFORE = re.compile(r"\b(?:series|serie|serien|reihe|vol|volume|vols|take|takes|cat|catalog|catalogue|matrix|mx)\b[\s,.:]*$", re.I)
_ROMAN_BEFORE_WORD = re.compile(r"\b([IVXLC]{1,6})\.\s*\[?\s*([^\W\d_]+)")
_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}

# --- keys --------------------------------------------------------------------------------------------------
_GERMAN_KEY = re.compile(r"(?<![^\W\d_])([A-Ha-h](?:is|es|s)?)[\s-]*(Dur|Moll)(?![^\W\d_])", re.I)
_ENGLISH_KEY = re.compile(
    r"(?<![^\W\d_])(?:((?-i:[A-G]))|(?<=\bin )([a-g]))(?:[\s-]*(flat|sharp)|([♭♯]))?[\s-]+(major|minor)(?![^\W\d_])", re.I)

# --- genres ------------------------------------------------------------------------------------------------
# (genre, stems, compounds allowed: "Klaviersonate", "Streichquartett")
_GENRE_SPECS = [
    ("symphony", ("sinfonie", "symphonie", "symphony", "sinfonia"), True),
    ("sonata", ("sonate", "sonata", "sonatine"), True),
    ("concerto", ("konzert", "concerto", "concert"), True),
    ("quartet", ("quartett", "quartet"), True),
    ("quintet", ("quintett", "quintet"), True),
    ("trio", ("trio",), True),
    ("suite", ("suite",), True),
    ("mass", ("messe", "mass", "missa"), False),
]
# "Menuetto and Trio", "Scherzo - Trio": a movement label, not the genre.
_TRIO_MOVEMENT = re.compile(r"\b(?:menuett?o?|minuet(?:to)?|scherzo)\s*,?\s*trio\b|(?:\b(?:and|und)\b|&|[–—-])\s*trio\b", re.I)
_PLURAL = r"(?:n|en|s|es|e|i)?"
_GENRES = [(genre, re.compile(r"(?<![a-z])" + (r"[a-z]*" if compound else "") + "(?:" + "|".join(stems) + ")"
                              + _PLURAL + r"(?![a-z])"))
           for genre, stems, compound in _GENRE_SPECS]


def _genres_of(folded: str) -> set[str]:
    return {genre for genre, rx in _GENRES if rx.search(folded)}


def _roman(s: str) -> int:
    total = 0
    for c, nxt in zip(s, s[1:] + " "):
        v = _ROMAN[c]
        total += -v if nxt in _ROMAN and _ROMAN[nxt] > v else v
    return total


def _pitch_german(name: str) -> str:
    return name.lower()


def _pitch_english(letter: str, accidental: str | None) -> str:
    letter = letter.lower()
    if accidental in ("flat", "♭"):
        return "b" if letter == "b" else letter + ("s" if letter in "ae" else "es")
    if accidental in ("sharp", "♯"):
        return letter + "is"
    return "h" if letter == "b" else letter


def text_signals(text: str | None) -> Signals:
    if not text:
        return EMPTY
    catalogue, members, keys = set(), set(), set()
    for system, rx in _CATALOGUE:
        for m in rx.finditer(text):
            catalogue.add((system, ":".join(g.lstrip("0") or "0" if g.isdigit() else g for g in m.groups())))
    for m in _NUMBERED.finditer(text):
        if not _SERIES_BEFORE.search(text[:m.start()]):
            members.add(str(int(m.group(1))))
    for m in _ROMAN_BEFORE_WORD.finditer(text):
        if _genres_of(fold(m.group(2))):
            members.add(str(_roman(m.group(1))))
    for m in _GERMAN_KEY.finditer(text):
        keys.add((_pitch_german(m.group(1)), m.group(2).lower() == "dur"))
    for m in _ENGLISH_KEY.finditer(text):
        accidental = (m.group(3) or m.group(4) or "").lower() or None
        keys.add((_pitch_english(m.group(1) or m.group(2), accidental), m.group(5).lower() == "major"))
    return Signals(frozenset(catalogue), frozenset(members), frozenset(keys),
                   frozenset(_genres_of(fold(_TRIO_MOVEMENT.sub(" ", text)))))


def work_signals(titles: Iterable[str], catalogue_no: str | None, work_type: str | None) -> Signals:
    """Everything the titles, the catalogue number and the work type of a work say."""
    sig = text_signals(catalogue_no)
    for title in titles:
        sig = sig.merged(text_signals(title))
    if work_type:
        sig = sig.merged(Signals(genres=frozenset(_genres_of(fold(work_type)))))
    return sig


def _disjoint(a: frozenset, b: frozenset) -> bool:
    return bool(a) and bool(b) and a.isdisjoint(b)


def catalogue_conflict(a: Signals, b: Signals) -> bool:
    """Both name numbers of one catalogue system and share none of them."""
    for system in {s for s, _ in a.catalogue} & {s for s, _ in b.catalogue}:
        if {n for s, n in a.catalogue if s == system}.isdisjoint({n for s, n in b.catalogue if s == system}):
            return True
    return False


def contradicts(side: Signals, work: Signals) -> bool:
    """The two cannot be the same work: a catalogue conflict, or keys, genres or members that exclude each other."""
    # Member numbers count overall ("Sonate Nr. 9") or within an opus ("op. 14, Nr. 1"): comparable only
    # when no catalogue number is involved or both name the same one.
    members_comparable = (not side.catalogue and not work.catalogue) or bool(side.catalogue & work.catalogue)
    return (catalogue_conflict(side, work) or _disjoint(side.keys, work.keys)
            or _disjoint(side.genres, work.genres) or (members_comparable and _disjoint(side.members, work.members)))

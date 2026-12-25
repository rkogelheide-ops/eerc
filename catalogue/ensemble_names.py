"""Name keys for linking credited ensemble names to ensemble entries (#266).

Pure functions, no database and no import of `catalogue.name_linking` (which
imports this module). The rules are those of the spec section "Name keys"
(docs/superpowers/specs/2026-12-25-ensemble-linking-266.md):

- k0: casefolded, accents stripped, punctuation dropped (exact key).
- k1: k0 without connector words and possessive "'s", ensemble words mapped to
  one canonical form, compounds split ("Tanzorchester" -> "tanz orch"), words
  sorted and distinct (normalised key).
- k2: k1 of the name without "<...>" and without a trailing ", <place>"
  (place-free key).

A leading "d'" / "l'" is dropped in every key, so "D'Oyly Carte Opera Company"
and "d'Oyly Carte Opera Company" give the same keys on both sides.
"""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field

ENSEMBLE_WORDS: dict[str, str] = {
    **dict.fromkeys(
        ("orchestra", "orchestre", "orchester", "orchesters", "orkester", "orkest", "orquesta", "orch"), "orch"),
    **dict.fromkeys(("kapelle",), "kapelle"),
    **dict.fromkeys(("quartett", "quartet", "quatuor", "quartetto"), "quartet"),
    **dict.fromkeys(("chor", "chorus", "choir", "choeur", "coro"), "chor"),
    "band": "band",
    "trio": "trio",
    "ensemble": "ensemble",
}

CONNECTOR_WORDS = frozenset(
    "the das die der den dem le la les l d il lo gli i a de des du di del della dell of von vom and und et e y "
    "his her sein seine seinem seiner son sa ses mit with s".split())

GENERIC_WORDS = frozenset(
    set(ENSEMBLE_WORDS.values())
    | set("""symphony symphonie symphonique sinfonie sinfonia sinfonico sinfonica symphonic
    philharmonic philharmonisches philharmonie philharmonique filarmonica grosses grosse grossen gross great grand
    grande kleines kleine small tanz dance danse salon streich string kammer chamber blas brass militar military
    militaire jazz opera oper opern studio rundfunk radio concert concerts konzert unterhaltungs harmonie mixed
    gemischter male manner damen frauen kinder knaben boys girls ladies mens instrumental vocal hawaiian original
    novelty dixieland swing schrammel bauern volks folk theater theatre theatro teatro accompanying begleit""".split()))

_LEADING_ELISION = re.compile(r"^(?:d|l)['’]")
_POSSESSIVE = re.compile(r"['’]s\b")
_ANGLE = re.compile(r"<[^>]*>")
_TRAILING_PLACE = re.compile(r",\s*[^,]{2,25}$")
_NON_WORD = re.compile(r"[^\w]+")
_MEMBERS = re.compile(
    r"^\s*(?:(?:mitglieder|mitgl\.?)\s+(?:des|der)\b\s*|members\s+of\b(?:\s+the\b)?\s*|membri\s+(?:della|del)\b\s*"
    r"|membri\s+dell['\u2019]\s*)(?P<rest>\S.*?)\s*$", re.IGNORECASE)
_MIN_COMPOUND_PREFIX = 3


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.replace("ß", "ss")


def _words(text: str, drop_possessive: bool = False) -> list[str]:
    text = _LEADING_ELISION.sub("", _fold(text).strip())
    if drop_possessive:
        text = _POSSESSIVE.sub("", text)
    return [w for w in _NON_WORD.sub(" ", text.replace("'", " ").replace("’", " ")).split() if w]


def _split_compound(word: str) -> list[str]:
    if word in ENSEMBLE_WORDS:
        return [word]
    for ending in sorted(ENSEMBLE_WORDS, key=len, reverse=True):
        if word.endswith(ending) and len(word) - len(ending) >= _MIN_COMPOUND_PREFIX:
            return [word[:-len(ending)], ending]
    return [word]


def _k1(name: str) -> str:
    result = set()
    for word in _words(name, drop_possessive=True):
        for part in _split_compound(word):
            if part in CONNECTOR_WORDS:
                continue
            result.add(ENSEMBLE_WORDS.get(part, part))
    return " ".join(sorted(result))


def keys(name: str) -> tuple[str, str, str]:
    """Return (k0, k1, k2) of a name; an empty string where a key has no words."""
    k0 = " ".join(_words(name))
    stripped = _ANGLE.sub(" ", name).strip()
    k2 = _k1(_TRAILING_PLACE.sub("", stripped))
    return k0, _k1(name), k2


def is_generic(name: str) -> bool:
    """True when the normalised key holds no word outside GENERIC_WORDS."""
    return all(word in GENERIC_WORDS for word in _k1(name).split())


def members_rest(name: str) -> str | None:
    """The rest after "Mitglieder des/der", "Members of (the)", "Membri del/della/dell'", else None."""
    match = _MEMBERS.match(name)
    return match.group("rest") if match else None


@dataclass
class EnsembleIndex:
    """Entry IDs per key, one dict per key level (k0, k1, k2)."""

    exact: dict[str, frozenset[int]] = field(default_factory=dict)
    normalised: dict[str, frozenset[int]] = field(default_factory=dict)
    place_free: dict[str, frozenset[int]] = field(default_factory=dict)


def _linkable(key_tuple: tuple[str, str, str]) -> bool:
    """False when the normalised or the place-free key is generic (or empty)."""
    return not is_generic(key_tuple[1]) and not is_generic(key_tuple[2])


def build_index(names: Iterable[tuple[int, str]]) -> EnsembleIndex:
    """Index (entry ID, name) pairs by the three keys; generic names are skipped."""
    levels: tuple[dict[str, set[int]], ...] = (defaultdict(set), defaultdict(set), defaultdict(set))
    for entry_id, name in names:
        key_tuple = keys(name)
        if not _linkable(key_tuple):
            continue
        for level, key in zip(levels, key_tuple):
            level[key].add(entry_id)
    return EnsembleIndex(*({key: frozenset(ids) for key, ids in level.items()} for level in levels))


def candidates(name: str, index: EnsembleIndex) -> frozenset[int]:
    """The entries of the first key level that finds any; empty for a generic name."""
    key_tuple = keys(name)
    if not _linkable(key_tuple):
        return frozenset()
    for table, key in zip((index.exact, index.normalised, index.place_free), key_tuple):
        found = table.get(key)
        if found:
            return found
    return frozenset()


def decide(name: str, present: Collection[int], index: EnsembleIndex) -> tuple[int, str] | None:
    """Return (entry ID, method) or None. A members credit is decided on the rest of the name."""
    rest = members_rest(name)
    if rest is not None:
        found = decide(rest, present, index)
        return (found[0], "ensemble_members") if found else None
    found_ids = candidates(name, index)
    if len(found_ids) == 1:
        return next(iter(found_ids)), "unique_name"
    on_recording = found_ids & set(present)
    if len(found_ids) > 1 and len(on_recording) == 1:
        return next(iter(on_recording)), "recording_context"
    return None

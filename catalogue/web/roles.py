"""Map raw credit role strings from the various sources to a few categories."""

import re

# Aliased to "_" so pybabel extracts the labels.
from flask_babel import lazy_gettext as _

CATEGORIES = (
    "vocal", "instrumental", "conductor", "ensemble", "accompanist",
    "performer", "composer", "lyricist", "arranger", "other",
)
PERFORMING = {"vocal", "instrumental", "conductor", "ensemble", "accompanist", "performer"}

_RELATOR = {
    "721": "vocal", "545": "instrumental", "590": "performer",
    "250": "conductor", "195": "conductor", "230": "composer",
    "070": "lyricist", "480": "lyricist", "520": "lyricist", "030": "arranger",
}
_VOICE_WORDS = ("sopran", "alt", "tenor", "bariton", "bass", "gesang", "mezzosopran")
_VOICE_PREFIXES = ("sopran", "tenor", "bariton", "mezzosopran", "gesang")
_INSTRUMENT_WORDS = (
    "instrumentalist", "piano", "klavier", "violin", "violine", "cello", "viola",
    "trumpet", "trombone", "saxophone", "sax", "clarinet", "flute", "oboe", "horn",
    "tuba", "guitar", "banjo", "bass", "drums", "percussion", "organ", "orgel",
    "accordion", "harp", "vibraphone", "xylophone",
)
_COMPOSER = ("komponist", "composed by", "music by", "written-by", "written by", "songwriter")
_LYRICIST = ("librettist", "texter", "autor", "lyrics by", "words by", "libretto by")
_ARRANGER = ("arranged by", "orchestrated by", "bearbeiter")
_ENSEMBLE = ("orchestra", "band", "ensemble", "choir", "chorus", "chor")


def _has_voice_word(rest: str) -> bool:
    for token in re.findall(r"[^\W\d_]+", rest):
        if token in _VOICE_WORDS or token.startswith(_VOICE_PREFIXES):
            return True
    return False


def role_category(raw: str | None) -> str:
    text = re.sub(r"\[[^\]]*\]", "", raw or "").strip().casefold()
    if not text:
        return "performer"
    if re.fullmatch(r"\d{3}", text):
        return _RELATOR.get(text, "other")
    if "dirigent" in text or "conductor" in text:
        return "conductor"
    if "interpret" in text:
        rest = text.partition(",")[2].strip()
        if not rest:
            return "performer"
        return "vocal" if _has_voice_word(rest) else "instrumental"
    if "vocal" in text or "voice" in text:
        return "vocal"
    if "accompanied by" in text:
        return "accompanist"
    # Arranger before ensemble: "orchestrated by" contains "orchestra".
    if any(w in text for w in _ARRANGER):
        return "arranger"
    if any(w in text for w in _ENSEMBLE):
        return "ensemble"
    if any(w in text for w in _COMPOSER):
        return "composer"
    if any(w in text for w in _LYRICIST):
        return "lyricist"
    if any(w in text for w in _INSTRUMENT_WORDS):
        return "instrumental"
    return "other"


def category_label(category: str) -> str:
    return _LABELS.get(category, _LABELS["other"])


_LABELS = {
    "vocal": _("Vocal"),
    "instrumental": _("Instrument"),
    "conductor": _("Conductor"),
    "ensemble": _("Ensemble"),
    "accompanist": _("Accompaniment"),
    "performer": _("Performer"),
    "composer": _("Composition"),
    "lyricist": _("Lyrics"),
    "arranger": _("Arrangement"),
    "other": _("Other"),
}

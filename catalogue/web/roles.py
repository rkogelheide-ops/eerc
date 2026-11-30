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
_VOICE_TOKEN = re.compile(
    r"(mezzo)?sopran|(counter|kontra)?tenor|(bass)?bariton|gesang|contralto"
    r"|alt|alto|altist(in)?|bass"
)
_INSTRUMENT_WORDS = (
    "instrumentalist", "piano", "klavier", "violin", "violine", "cello", "viola",
    "trumpet", "trombone", "saxophone", "sax", "clarinet", "flute", "oboe", "horn",
    "tuba", "guitar", "banjo", "bass", "drums", "percussion", "organ", "orgel",
    "accordion", "harp", "vibraphone", "xylophone", "bandoneon",
    # Agent nouns as credited on Discogs.
    "pianist", "violinist", "cellist", "violist", "guitarist", "bassist", "drummer",
    "percussionist", "organist", "saxophonist", "clarinettist", "clarinetist",
    "flautist", "flutist", "trumpeter", "trombonist", "harpist", "accordionist",
    "banjoist", "oboist", "hornist", "tubist", "xylophonist", "vibraphonist",
)


def _words(*alternatives: str, stem: bool = False) -> re.Pattern:
    """Pattern for whole words or phrases; with stem=True only the start is anchored
    (German stems such as "komponist" also match "komponistin")."""
    body = "|".join(re.escape(a) for a in alternatives)
    return re.compile(r"\b(?:" + body + ")" + ("" if stem else r"(?:s|in|innen)?\b"))


_CONDUCTOR = _words("dirigent", "conductor", stem=True)
_VOCAL = _words("vocal", "voice", stem=True)
_ARRANGER = _words("arranged by", "orchestrated by", "bearbeiter", stem=True)
_ENSEMBLE = _words("orchestra", "band", "ensemble", "choir", "chorus", "chor")
_COMPOSER = _words(
    "komponist", "composed by", "music by", "written-by", "written by", "songwriter",
    stem=True,
)
_LYRICIST = _words(
    "librettist", "texter", "autor", "lyrics by", "words by", "libretto by", stem=True
)
_INSTRUMENT = _words(*_INSTRUMENT_WORDS)


def _has_voice_word(rest: str) -> bool:
    return any(
        _VOICE_TOKEN.fullmatch(t) or t.startswith(("sopran", "gesang"))
        for t in re.findall(r"[^\W\d_]+", rest)
    )


def role_category(raw: str | None) -> str:
    text = re.sub(r"\[[^\]]*\]", "", raw or "").strip().casefold()
    if not text:
        return "performer"
    if re.fullmatch(r"\d{3}", text):
        return _RELATOR.get(text, "other")
    if _CONDUCTOR.search(text):
        return "conductor"
    if "interpret" in text:
        rest = text.partition(",")[2].strip()
        if not rest:
            return "performer"
        return "vocal" if _has_voice_word(rest) else "instrumental"
    if _VOCAL.search(text):
        return "vocal"
    if "accompanied by" in text:
        return "accompanist"
    # Arranger before ensemble: "orchestrated by" contains "orchestra".
    if _ARRANGER.search(text):
        return "arranger"
    if _ENSEMBLE.search(text):
        return "ensemble"
    if _COMPOSER.search(text):
        return "composer"
    if _LYRICIST.search(text):
        return "lyricist"
    if _INSTRUMENT.search(text):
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

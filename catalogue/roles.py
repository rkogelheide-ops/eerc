"""Map raw credit role strings from the various sources to categories and terms."""

import re

CATEGORIES = (
    "vocal", "instrumental", "conductor", "ensemble", "accompanist",
    "performer", "composer", "lyricist", "author", "arranger", "other",
)
PERFORMING = frozenset(
    {"vocal", "instrumental", "conductor", "ensemble", "accompanist", "performer"}
)
AUTHORING = frozenset({"composer", "lyricist", "arranger", "author"})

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


# Controlled vocabulary for the specific role ("term") within a category.
TERMS = (
    "soprano", "mezzo-soprano", "contralto", "countertenor", "tenor", "baritone",
    "bass-baritone", "bass", "voice", "piano", "violin", "viola", "cello", "double-bass",
    "flute", "clarinet", "oboe", "trumpet", "trombone", "horn", "saxophone", "guitar",
    "banjo", "harp", "organ", "accordion", "bandoneon", "percussion", "drums",
    "xylophone", "conductor", "composer", "lyricist", "arranger",
)

_RELATOR_TERM = {
    "250": "conductor", "195": "conductor", "230": "composer",
    "070": "lyricist", "480": "lyricist", "520": "lyricist", "030": "arranger",
}

# Whole-word patterns (fullmatch on one token), most specific first.
_VOICE_TERMS = (
    (re.compile(r"mezzosopran\w*"), "mezzo-soprano"),
    (re.compile(r"sopran\w*|sopr"), "soprano"),
    (re.compile(r"countertenor|kontratenor"), "countertenor"),
    (re.compile(r"tenor\w*|ténor"), "tenor"),
    (re.compile(r"bassbariton\w*"), "bass-baritone"),
    (re.compile(r"bariton\w*"), "baritone"),
    (re.compile(r"contralto|alt|alto|altist(?:in)?"), "contralto"),
)
_INSTRUMENT_TERMS = (
    (re.compile(r"pian(?:o|ist\w*)|klavier\w*"), "piano"),
    (re.compile(r"violin\w*|violine"), "violin"),
    (re.compile(r"viola|violist\w*"), "viola"),
    (re.compile(r"cello|cellist\w*"), "cello"),
    (re.compile(r"(?:alt)?saxophon\w*|(?:alt)?sax|saxophonist\w*"), "saxophone"),
    (re.compile(r"clarinet\w*|clarinettist\w*"), "clarinet"),
    (re.compile(r"flute|flutist\w*|flautist\w*"), "flute"),
    (re.compile(r"oboe|oboist\w*"), "oboe"),
    (re.compile(r"trumpet\w*"), "trumpet"),
    (re.compile(r"trombon\w*"), "trombone"),
    (re.compile(r"horn|hornist\w*"), "horn"),
    (re.compile(r"guitar\w*"), "guitar"),
    (re.compile(r"banjo\w*"), "banjo"),
    (re.compile(r"harp\w*"), "harp"),
    (re.compile(r"organ|organist\w*|orgel"), "organ"),
    (re.compile(r"accordion\w*"), "accordion"),
    (re.compile(r"bandoneon"), "bandoneon"),
    (re.compile(r"percussion\w*"), "percussion"),
    (re.compile(r"drums|drummer"), "drums"),
    (re.compile(r"xylophon\w*"), "xylophone"),
)


def role_term(raw: str | None) -> str | None:
    """The specific role within the category, from `TERMS`, or None if unknown."""
    text = re.sub(r"\[[^\]]*\]", "", raw or "").strip().casefold()
    if not text:
        return None
    if re.fullmatch(r"\d{3}", text):
        return _RELATOR_TERM.get(text)
    if _CONDUCTOR.search(text):
        return "conductor"
    if _ARRANGER.search(text):
        return "arranger"
    if _COMPOSER.search(text):
        return "composer"
    if _LYRICIST.search(text):
        return "lyricist"
    tokens = re.findall(r"[^\W\d_]+", text)
    # Only look for terms that fit the category, so "Tenor Saxophone" is not a tenor.
    category = role_category(raw)
    # Foreign single words ("tenore", "sopr.") have no category; they are voice terms only.
    candidates = (_INSTRUMENT_TERMS,) if category == "instrumental" else (_VOICE_TERMS,)
    for patterns in candidates:
        for token in tokens:
            for pattern, term in patterns:
                if pattern.fullmatch(token):
                    return term
    # A bare "Bass" is voice or instrument; only the Interpret form is taken as the voice.
    if category == "vocal" and "interpret" in text and "bass" in tokens:
        return "bass"
    if category == "vocal" and _VOCAL.search(text):
        return "voice"
    return None

"""Map raw credit role strings from the various sources to categories and terms."""

import re
import unicodedata
from functools import lru_cache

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
    category = _base_category(raw)
    if category == "other":
        hit = role_word(raw or "")
        if hit:
            return hit[0]
    return category


def _clean(raw: str | None) -> str:
    """Casefolded role without Discogs [notes]; "Bass-Bariton" as one word, so its "bass"
    is not taken for the instrument."""
    text = re.sub(r"\[[^\]]*\]", "", raw or "").strip().casefold()
    return re.sub(r"\bba(?:ss|ß)-bariton", "bassbariton", text)


def _base_category(raw: str | None) -> str:
    text = _clean(raw)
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
    text = _clean(raw)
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
    hit = role_word(text)
    if hit and text not in ("bass", "baß"):  # a bare "Bass" stays ambiguous (voice or instrument)
        return hit[1]
    category = _base_category(raw)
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


# Role words as written in free-text credits (DNB notes) in German, English, Italian,
# French, Spanish, Dutch and Swedish: phrase -> (category, term). Matched against a
# whole casefolded phrase of one to four words.
def _instr(core: str) -> str:
    return (r"(?:am |an der |a\. d\. |at the |au |al |à |mit |with |solo de |assolo di )?(?:" + core + r")(?: i{1,3})?"
            r"(?:[- ]?(?:begleitung|begl\.|solo|accomp\.|accompaniment|acc\.|obbligato|chorus)"
            r")?(?: (?:by|played by|par|de|von))?")


_ROLE_WORD_SPEC = (
    (r"dir\.?|dirig\.?|dirigt\.?|dirigent(?:in)?|dirigiert von|dirigé par|direction|sous la direction de"
     r"|under the direction of|cond\.?|cond\. by|conducted by|conductor|conducting|leitung|ltg\.?|leitg\.?"
     r"|(?:unter|unt\.) (?:der |d\. )?(?:persönl(?:\.|icher) )?leit(?:ung|g?\.)(?: von)?(?: (?:seines|ihres|des|d\.) \S+)?|unter"
     r"|(?:hof|ober)?kapellm(?:eister|str)?\.?|(?:ober)?musik(?:er)?m(?:eister|str)?\.?|(?:general)?musikdir(?:ektor|\.)|condr?\.|cd\.|dir\.? par|leitung v(?:on|\.)"
     r"|chef d'orch(?:estre|\.)?|diretta da|diretto da|diretti da|diretto dal m\.o|direttore|direc\.?"
     r"|dirección|dirigida por(?: el)?|dirigido por(?: el)?|mtro\.?|onder leiding van|o\.l\.v\."
     r"|(?:recorded )?under (?:the )?direction of|chormeister|chorleiter|bandmaster|direktor|directed by|cond\. b\.|musical direction(?: and leader)?|sob a regencia de|vezényel", "conductor", "conductor"),
    (r"comp\.|composer|komp\.", "composer", "composer"),
    (r"mezzo[- ]?sopran(?:o|istin)?", "vocal", "mezzo-soprano"),
    (r"sopran(?:o|istin)?(?:-léger)?|sopr\.?|sop\.|soprani|tiple", "vocal", "soprano"),
    (r"(?:counter|kontra)tenor", "vocal", "countertenor"),
    (r"tenor(?:e|ist)?|ténor|ten\.", "vocal", "tenor"),
    (r"bass-?bariton(?:e)?|baß-bariton", "vocal", "bass-baritone"),
    (r"bariton(?:e|o)?|baryton|bartion|bar\.", "vocal", "baritone"),
    (r"alt(?:istin)?|alto|contralto|cont\.?", "vocal", "contralto"),
    (r"bass|baß|basso|basse(?: chantante)?", "vocal", "bass"),
    (r"gesang|ges\.|gesungen von(?: der| dem)?|gesungen vom|sung by|vocal(?:s| by)?|vocalists?"
     r"|vocalistin|(?:with )?vocal (?:chorus|refrain)(?: by)?|refrain(?:gesang)?|chanté par|chantée par"
     r"|chanteuse(?: légère)?|chanteur|cantato da|cantado por(?: el| la)?|gezongen door|sjungen a[fv]"
     r"|sunget af|sang av|zpívá|chté\.? par|\w*duett|(?:\w+ )?sång|\w*sångerska(?:n)?|sjunget a[fv]|humming by|hummed by|whistling by|(?:comedy |novelty |vocal )?chorus by|(?:gesangs)?duett|duet|\w*s[äa]nger(?:in)?"
     r"|(?:ober)?kantor|cantor|vissångar(?:e|en)", "vocal", "voice"),
    (_instr(r"flügelhorn|zither|cither|mandoline?|glockenspiel|celesta|cembalo|harpsichord|cor anglais|harmonium|okarina|ocarina"
            r"|mundharmonika|harmonica|vibraphon(?:e)?|vibes|tuba|fagott|bassoon|posthorn|laute"), "instrumental", None),
    (_instr(r"[\w-]*flügel|piano(?:forte)?|pianof\.|klavier|hammerklavier|pianist(?:in)?|[\w-]*flygel"),
     "instrumental", "piano"),
    (_instr(r"(?:violon)?cello|'cello|violoncelle|cellist(?:in)?"), "instrumental", "cello"),
    (_instr(r"violine?|violin\w*|geige|violon|violino|violinist(?:in)?"), "instrumental", "violin"),
    (_instr(r"viola|bratsche|violist(?:in)?"), "instrumental", "viola"),
    (_instr(r"kontrabass|kontrabaß|double[- ]bass|contrabass|string bass|bass"), "instrumental", "double-bass"),
    (_instr(r"(?:tenor-|alt-|bariton-|sopran-)?saxophon(?:e|ist)?|(?:tenor[ -]|alto |alt-|baritone )?sax(?:es|\.)?"),
     "instrumental", "saxophone"),
    (_instr(r"klarinette|clarinet(?:te)?|clarinetto|clarionet|klarinettist|clarinettist"),
     "instrumental", "clarinet"),
    (_instr(r"flöte|flute|flûte|flauto|flötist(?:in)?|flautist|flutist"), "instrumental", "flute"),
    (_instr(r"oboe|hautbois|oboist"), "instrumental", "oboe"),
    (_instr(r"piston|trompete|trumpet|tromp\.|trompette|tromba|kornett|cornet|trompeter|trumpeter"),
     "instrumental", "trumpet"),
    (_instr(r"posaune|trombone|posaunist|trombonist"), "instrumental", "trombone"),
    (_instr(r"horn|waldhorn|hornist"), "instrumental", "horn"),
    (_instr(r"harfe|harp|harpe|arpa|harfenist(?:in)?|harpist"), "instrumental", "harp"),
    (_instr(r"(?:\w+[- ])?(?:orgel|organ)|orgue|organo|organist(?:in)?"), "instrumental", "organ"),
    (_instr(r"gitarre|guitarre|guitar|guitares?|chitarra|gitarrist|guitarist"), "instrumental", "guitar"),
    (_instr(r"banjo"), "instrumental", "banjo"),
    (_instr(r"akkordeon|accordion|accordéon|ziehharmonika|handharmonika|harmonika|fisarmonica"),
     "instrumental", "accordion"),
    (_instr(r"bandoneon"), "instrumental", "bandoneon"),
    (_instr(r"xylophon(?:e)?"), "instrumental", "xylophone"),
    (_instr(r"schlagzeug|schlgz\.|drums?|drummer"), "instrumental", "drums"),
    (_instr(r"percussion"), "instrumental", "percussion"),
    (r"begleitung|accompanied by|accompaniment by|accomp\.?(?: by)?|acc\.?(?: by)?|acomp\.?"
     r"|begleitet v(?:on|\.)|begleiter(?:in)?|ackomp\.?|accompagnement(?: de| par)?|acompañamiento(?: de)?|kisér(?:i)?",
     "accompanist", None),
    (r"gespielt von(?: der| dem)?|gespielt vom|played by|joué par|exécuté par|interprété par|interprétée par"
     r"|eseguito da|vorgetragen von|gesprochen von|gepfiffen von|inspelad(?:e|t)? a[fv]|spelad(?:t)? a[fv]|spelat a[fv]|gespeeld door|exécutée par|mitw\.|mitwirkende?|whistled by|introduced by|announced by|featuring|solist(?:in)?|soloist|humorist|komiker|comedian|comedienne|kunstpfeifer",
     "performer", None),
)
_ROLE_WORDS = [(re.compile(p), c, t) for p, c, t in _ROLE_WORD_SPEC]


def normalize(text: str) -> str:
    """Composed accents: DNB writes "te\u0301nor" and "Sae\u034f\u0308ns" with combining marks."""
    return unicodedata.normalize("NFC", text.replace("\u034f", ""))


# Pure and asked about the same words over and over by the credit parser.
@lru_cache(maxsize=65536)
def role_word(phrase: str) -> tuple[str, str | None] | None:
    """(category, term) of a role word or phrase as written ("Dir.", "am Flügel",
    "Tenor-Saxophon", "sous la direction de"), or None."""
    key = re.sub(r"\s+", " ", normalize(phrase).strip().rstrip(":").strip()).casefold()
    for pattern, category, term in _ROLE_WORDS:
        if pattern.fullmatch(key):
            return category, term
    return None

"""Parse DNB credit lines into names and roles.

245 $c (statement of responsibility) names the authors of the work; 500 $a notes
name performers in free text, in German, English, Italian, French, Spanish,
Dutch and Swedish. Role words map through `catalogue.roles.role_word`.

Precision first, and nothing vanishes: a sentence the parser cannot read, or
whose names would not all end up in a credit, is kept whole as one `performer`
credit instead of guessing names from it. Every credit keeps the line it came
from in `source_text`.
"""

import re
from functools import lru_cache
from typing import NamedTuple

from catalogue.importers.model import PersonCredit
from catalogue.roles import normalize, role_word


class _Role(NamedTuple):
    word: str  # as written in the line
    category: str
    term: str | None


# ---------------------------------------------------------------- vocabulary

_TITLES = re.compile(
    r"dr\.|prof\.|proff\.|professor|professeur|cav\.|comm\.|kgl\.|königl\.|k\.u\.k\.|studienrat|herr|frau"
    r"|fräulein|frl\.|melle\.?|mlle\.?|mme\.?|madame|monsieur|mr\.?|mrs\.?|miss|master|sir|sig\.|sig\.ra"
    r"|signor|signora|sr\.|señor|señora|srta\.|lieut\.|lt\.|capt\.|pvt\.|sgt\.|m\.o|maestro|reverend|rev\."
    r"|ecc\.|kongl\.?|kungl\.?|don|orchesterbegl\.|orchester-?begleitung|komponist(?:en)?|st\.")
# "von Emil Waldteufel", "Par Richard Tauber", "av Sten Axelson": "by", only first in a piece.
_BY_WORDS = {"von", "vom", "par", "por", "av", "af", "door", "by", "v."}
# Ensemble labels that only count with a colon ("orchestre: membres de ..."), never "Orchester Fred Hermann".
_COLON_ENSEMBLE = re.compile(r"orchestre|orchester|orchestra|chor|chœur|kapelle|begleitorchester")
# Descriptive job nouns used like titles: "Kammervirtuosen", "Meisterjodlerin", "Vortragskünstler".
_JOB = re.compile(r"[\w-]*(?:meister(?:in)?|virtuos(?:e|en|in)|jodler(?:in)?|künstler(?:in)?|schauspieler(?:in)?"
                  r"|humorist(?:in)?|komiker(?:in)?|sängerin|kantor)|meister\w*")
_AT = re.compile(r"(?:am|an der|a\. d\.|at the|au|al|à la) ([\w'-]+)")

_NATIONALITY = {
    "english", "german", "french", "italian", "spanish", "russian", "swedish", "danish", "norwegian", "dutch",
    "polish", "czech", "hungarian", "latin", "neapolitan", "american", "portuguese", "hebrew", "yiddish",
    "finnish", "svensk", "svenska", "deutsch", "italienisch", "französisch", "englisch", "spanisch", "russisch",
    "français", "francais", "italien", "espagnol", "ital", "ital.", "span.", "engl.", "deutsch.", "dansk",
    "allemand", "allemande", "anglais", "anglaise", "italienne", "russe", "schwedisch", "dänisch", "norwegisch",
    "ungarisch", "tschechisch", "polnisch", "holländisch", "bohemian", "bohémien", "wienerisch", "bayrisch",
    "italiano", "italiana", "austrian", "österreichisch", "tedesco", "americano", "español", "francese",
    "whispering", "comic", "jodlingsong", "männerstimme", "frauenstimme", "kinderstimme", "rumba", "waltz",
    "cigány", "spieler", "kommandos", "hague", "corps", "slowfox", "quickstep", "march", "shimmy", "onestep", "bolero", "beguine", "terzette", "manuskript",
    "jiddisch", "hebräisch", "lateinisch", "neapolitanisch", "gesungen", "schweiz.", "slov", "slov.",
    "slovak", "tschech.", "ungar.", "poln.", "russ.", "schwed.", "dän.", "norw.",
    "jewish", "irish", "scottish", "scotch", "welsh", "flemish", "turkish", "greek", "japanese", "chinese",
    "ukrainian", "romanian", "rumanian", "bulgarian", "serbian", "croatian", "slovenian", "lithuanian",
    "latvian", "estonian", "mexican", "cuban", "argentine", "argentinian", "brazilian", "hawaiian", "indian",
    "arabic", "armenian", "gipsy", "gypsy", "creole",
}
# Genre and form nouns: "Yodle song", "Chant duo", "Konkanim goan folk song" describe the piece, not a person.
_GENRE = {
    "song", "songs", "duo", "duet", "lied", "lieder", "chanson", "chansons", "march", "waltz", "foxtrot", "tango",
    "blues", "polka", "couplet", "potpourri", "jodel", "humoreske", "rumba", "bolero", "shimmy", "onestep",
    "quickstep", "slowfox", "beguine", "tune", "tunes", "melody", "melodies", "medley", "dance", "dances", "ballad",
    "hymn", "carol", "chant", "air", "aria", "romance", "serenade", "selection", "fantasia", "sketch", "recitation",
    # sounds that accompany a band: "Chorus w. Yodle", "Orchestra with chimes"
    "yodle", "yodel", "yodelling", "yodling", "chimes", "bells", "effects", "comedy", "duologue",
}
# Endings of common nouns that describe the sound, not a person: "Kirchenglocken", "Glockengeläute".
_DESCRIPTOR_SUFFIXES = ("begleitung", "begl.", "solo", "gesang", "glocken", "geläut", "geläute", "stimme",
                        "stimmen", "song", "lied", "lieder")
_ATTR = {
    "in", "i.", "en", "auf", "im", "sung", "original", "key", "tonart", "whistling", "pfeifen",
    "kunstpfeifen", "solo", "d'orchestre", "mixte", "and", "und", "&", "et", "e", "y", "och", "u.", "with", "mit",
    "w.", "m.", "av.", "avec", "con", "med", "by", "of", "a", "an", "novelty", "orchestral", "instrumental",
    "swing", "song", "comedy", "operatic", "jodel", "mundart", "glocken", "glockengeläut", "begleitgesang",
    "chorgesang", "herrengesang", "herren-gesang", "refrängsång", "canto", "cantanto", "duologue", "music",
    "musik", "ritmi", "rythmes", "nr.", "no.", "piano", "acc.", "blues", "foxtrot", "tango", "walzer",
    "marsch", "polka", "humoreske", "couplet", "potpourri", "duo", "concerted", "vortrag", "kungl", "kongl",
    "kongl.", "städtisches", "städtische",
}
_GENERIC = {
    "großes", "grosses", "großem", "grossem", "großer", "grosser", "große", "grosse", "großen", "grand", "grande",
    "kleines", "kleinem", "kleiner", "gemischter", "gemischtes", "mixed", "full", "salon", "streich", "string",
    "tanz", "dance", "sinfonie", "symphonie", "symphony", "symphonic", "opern", "männer", "frauen", "damen",
    "kinder", "knaben", "kirchen", "bauern", "schrammel", "jazz", "blas", "militär", "kammer", "haus", "kur",
    "unterhaltungs", "jodler", "ballroom", "accordion", "vocal", "refrain", "the", "das", "der", "die",
    "des", "dem", "den", "ein", "eine", "einem", "les", "le", "la", "aus", "membres", "members", "mitgl.",
    "mitglieder", "mitgliedern", "original", "tiroler", "wiener", "bayrische", "bayerische", "bayrischer",
    "schweizer", "steirische", "steirisches", "deutsche", "deutschen", "deutsches", "begleit", "unter",
    "mitwirkung", "rhythmus", "accordéon", "accordéons", "akkordeon",
}
_PARTICLES = {"van", "von", "de", "dal", "di", "da", "du", "del", "della", "dei", "des", "la", "le", "ter",
              "ten", "zu", "y", "jr.", "jun.", "sen.", "d'", "v.", "ifj.", "id.", "dall'"}
_POSSESSIVE = {"s.", "sein", "seine", "seinem", "seinen", "seiner", "his", "her", "their", "ihr", "ihre",
               "ihrem", "ihren", "son", "sa", "ses", "leur", "sua", "suo", "sue", "su", "sus", "svým", "svou"}
_ENSEMBLE_WORDS = {
    "orchester", "orchesters", "orchestra", "orchestre", "orch.", "orch", "orq.", "orq", "orquesta",
    "orkester", "orkestern", "orkestret", "orchestr", "orchestru", "zenekar", "zenekara", "band", "kapelle",
    "kapela", "chor", "chores", "chœur", "choeur", "chœurs", "choeurs", "choir", "chorus", "coro", "ensemble",
    "quartett", "quartet", "quintett", "quintet", "sextett", "sextet", "terzett", "trio", "kvartett",
    "kvartetten", "singers", "regiment", "regt.", "regt", "regmt.", "reg.", "schrammeln", "gesellschaft",
    "groupe", "solisten", "regts.", "rgt.", "banda", "regimiento", "sextette", "quartette", "quintette", "orkest", "quatuor", "orchestrem", "corps", "musikkår", "kapel", "soloists", "players", "sinfoniker", "symphoniker", "philharmoniker", "sisters",
    "vokalisten", "society", "club", "duettisten", "gruppe", "staatsorch.", "staatskapelle",
}
_ENSEMBLE_SUFFIXES = ("gilde", "ensemble", "gruppe", "orchester", "orchesters", "kapelle", "chor", "quartett", "quintett", "sextett", "terzett",
                      "musik", "schrammeln", "band", "sinfoniker", "symphoniker", "sinfonikern", "symphonikern",
                      "orkester",
                      "orch.", "zenekar", "zenekara", "kvartetten", "kvartett")
_AFFILIATION = {"oper", "opéra", "opera", "staatsoper", "stadttheater", "hofoper", "hoftheater", "theater",
                "théâtre", "theatre", "scala", "comique", "metropolitan", "volksoper", "staatstheater",
                "landestheater", "opernhaus", "kirche", "conservatoire", "konservatorium", "opéra-comique"}
_PLACES = {
    "berlin", "wien", "vienna", "paris", "london", "münchen", "munich", "hamburg", "dresden", "leipzig", "köln",
    "stuttgart", "frankfurt", "hannover", "bremen", "nürnberg", "breslau", "königsberg", "prag", "praha",
    "praze", "budapest", "warschau", "moskau", "petersburg", "mailand", "milano", "milan", "rom", "roma",
    "rome", "neapel", "napoli", "madrid", "barcelona", "lisboa", "buenos", "aires", "new", "york", "chicago",
    "stockholm", "københavn", "kopenhagen", "oslo", "amsterdam", "haag", "brüssel", "bruxelles", "zürich",
    "basel", "bern", "luzern", "genf", "genève", "salzburg", "graz", "innsbruck", "linz", "monte-carlo",
    "england", "deutschland", "schweiz", "germany", "covent", "garden", "hilversum", "budapesti", "london.",
}
# Words of multi-word role phrases ("Gesungen von", "sous la direction de", "Text und Musik").
_PHRASE_WORDS = {
    "gesungen", "gespielt", "vorgetragen", "gesprochen", "sung", "played", "conducted", "chanté", "chantée",
    "exécuté", "interprété", "interprétée", "joué", "sous", "direction", "under", "cantado", "cantato",
    "eseguito", "diretta", "diretto", "diretti", "dirigida", "dirigido", "dirigé", "dirigiert", "sjungen",
    "sunget", "sang", "gezongen", "accompanied", "accompaniment", "regencia", "sob", "onder", "leiding",
    "begleitet", "assolo", "obbligato", "chef", "text", "texte", "worte", "words", "lyrics", "paroles",
    "musique", "mus.", "liv.", "lib.", "arrangiert", "bearbeitet", "arranged", "from", "fa-burden",
    "realized", "realised", "verfaßt", "verfasst", "geschrieben", "zusammengestellt", "compiled", "written", "meister", "unter", "unt.",
    "musik", "music", "begleitorchester",
    # 245 $c role phrases (#163): Czech, French, German translation, arrangement and cadenza credits
    "hudba", "slova", "sl.", "deutscher", "deutsche", "françaises", "arrangé", "arrangée", "arrangt", "arrgt.",
    "arrang.", "transcribed", "cadenza", "cadence", "kadenz", "scritta", "scritto", "espressamente",
}
_AFFILIATION_LINKS = {"by", "v.", "von", "vom", "der", "des", "dem", "de", "du", "la", "le", "of", "the", "at", "am",
                      "an", "im", "zu", "della", "del", "di", "au", "in"}
# "M." is Monsieur in French notes ("Chanté par M. Lestelly"), an initial elsewhere ("M. Sheridan - soprano").
_FRENCH = re.compile(r"(?i)\b(?:par|avec|chanté|chantée|ténor|baryton|basse|orchestre|accompagn\w*)\b|de l'")
_ARTICLES = {"die", "the", "les", "der", "das", "la", "le", "il", "de", "los", "las", "el"}
_LEADING_ARTICLE = re.compile(r"^(?:the|das|die|der|den|dem|les|la|le|il|el|a|az|d\.|l')\s*(?<=\s|')")
_ABBREVIATIONS = {
    "kapellm", "kapellmstr", "kgl", "königl", "prof", "proff", "dr", "lieut", "mlle", "melle", "mme", "mr",
    "mrs", "st", "cav", "comm", "sig", "ital", "ges", "berl", "philharm", "mitgl", "gren", "regt", "ad", "jr",
    "jun", "sen", "begl", "orchesterbegl", "ca", "nr", "op", "no", "vgl", "av", "leit", "adapt", "arr", "bearb",
    "frl", "hr", "geb", "unt", "gebr", "kaiserl", "russ", "österr", "bayr", "preuss", "sächs", "württ",
    "herzogl", "großherzogl", "fürstl", "kongl", "kungl", "städt", "mitw", "condr", "ehem", "freih", "vorm",
    "generalmusikdir", "musikdir", "instr", "ref", "refr", "regts", "retg", "lt", "capt", "pvt", "sgt", "sr", "ecc", "rev", "verst", "rob", "staatl",
}

NOT_PERFORMER = re.compile(
    r"(?i)(\baufgenommen|aufnahme|laut\b|vgl\b|siehe|matrize|etikett|reproduktion|digitalisat|katalog"
    r"|musterplatte|labeletikett|recording|published|quelle\b|permission|erlös)")
YEAR = re.compile(r"(?<!\d)\d{4}(?!\d)")
# "Hammerklavier aus dem Jahre 1790": a year describing an instrument, not the recording.
_OBJECT_YEAR = re.compile(r"(?i)\s*\b(?:aus dem|vom) jahre?\s+\d{4}")
_PLACEHOLDER = re.compile(r"\x00(\d+)\x00")
_LETTER = re.compile(r"[^\W\d_]")
# Unions of the vocabulary, built once: the parser asks about every token many times.
_NOT_NAME_WORDS = frozenset(_ATTR | _GENERIC | _NATIONALITY | _PARTICLES | _POSSESSIVE | _ARTICLES | _AFFILIATION
                            | _PLACES | _AFFILIATION_LINKS | _PHRASE_WORDS)
_DESCRIPTIVE_WORDS = frozenset(_ATTR | _NATIONALITY | _GENRE)
_COMMON_WORDS = frozenset(_ATTR | _NATIONALITY | _GENERIC | _PLACES | _AFFILIATION)
_PLURAL_NOUNS = frozenset(_ATTR | _GENRE | _AFFILIATION | _NATIONALITY)
# The string helpers below are pure functions of their arguments and the constant
# vocabulary above; the same tokens recur in every line, so their results are cached.
_CACHE = 65536


@lru_cache(maxsize=_CACHE)
def _bare(token: str) -> str:
    return re.sub(r"^[ld]'", "", normalize(token).strip(",;:\"'()[]!?«»").lower())


@lru_cache(maxsize=_CACHE)
def _lookup(phrase: str, colon: bool = False, first: bool = True) -> tuple[str | None, str | None] | None:
    """(category, term) of a role word, or (None, None) for a title; None if neither."""
    key = normalize(phrase).casefold()
    if _TITLES.fullmatch(key):
        return None, None
    hit = role_word(key)
    if hit:
        return hit
    if first and key in _BY_WORDS and phrase.strip()[:2] != "V.":  # "V. Zahradník" is an initial
        return "performer", None
    if colon and key == "sang":
        return "vocal", "voice"  # "Sang: Eddie Russell"; never the surname "Sang"
    if colon and _COLON_ENSEMBLE.fullmatch(key):
        return "ensemble", None
    if _JOB.fullmatch(key):
        return None, None
    m = _AT.fullmatch(key) if colon else None  # "am Polychord:" - an instrument the lexicon does not know
    if m and _bare(m.group(1)) not in _AFFILIATION | _PLACES:
        return "instrumental", None
    return None


def _is_role_word(word: str) -> bool:
    hit = _lookup(word, first=False)
    return bool(hit and hit[0])


def _has_role_word(text: str) -> bool:
    return any(_is_role_word(_bare(t)) for t in text.split())


@lru_cache(maxsize=_CACHE)
def _is_ensemble_token(token: str) -> bool:
    for part in _bare(token).split("-"):
        if part in _ENSEMBLE_WORDS:
            return True
        if any(part.endswith(s) and len(part) >= len(s) + 4 for s in _ENSEMBLE_SUFFIXES):
            return True
    return False


@lru_cache(maxsize=_CACHE)
def _known(token: str) -> bool:
    """A word that is not part of a name: role, title, attribute, ensemble word, place, filter word."""
    bare = _bare(token)
    if len(_LETTER.findall(bare)) <= 1:
        return True  # initials, numbers, punctuation
    if bare in _NOT_NAME_WORDS or bare.rstrip(".") in _NOT_NAME_WORDS or bare.rstrip(".") in _ABBREVIATIONS:
        return True
    if bare.endswith("s") and bare[:-1] in _PLACES:
        return True  # "Englands"
    stem = bare.rstrip(".")
    if "-" in stem and stem.replace("-", "") in _DESCRIPTIVE_WORDS:
        return True  # "Slow-fox"
    if _lookup(stem):
        return True  # "Hofopernsängerin."
    for plural in ("s", "es"):
        if stem.endswith(plural) and len(stem) - len(plural) >= 4 \
                and stem[:-len(plural)] in _PLURAL_NOUNS:
            return True  # "Operas", "Waltzes": a plural common noun
    if _lookup(bare) or _is_ensemble_token(bare) or NOT_PERFORMER.search(bare):
        return True
    if bare.endswith(_DESCRIPTOR_SUFFIXES + ("-",)) or bare.startswith("refrain"):
        return True  # also truncated words: "Refrainges", "Harmonika-"
    parts = [p for p in bare.split("-") if p]
    return len(parts) > 1 and _known(parts[-1])  # "Steinway-Flügel", "Tenor-Saxophon"


def _significant(text: str) -> set[str]:
    """Capitalised words that are not vocabulary: they must end up in a credit name."""
    tokens = text.split()
    # A word that starts a two-word role phrase is vocabulary too: "Wurlitzer Orgel".
    phrase = set()
    for i in range(len(tokens) - 1):
        hit = _lookup(f"{_bare(tokens[i])} {_bare(tokens[i + 1])}", tokens[i + 1].endswith(":"), first=False)
        if hit and hit[0]:
            phrase |= {i, i + 1}  # also "am Polychord:"
        elif tokens[i][:1].isupper() and re.search(r"(?:e|er|en|es)\.?$", tokens[i]) \
                and (_lookup(_bare(tokens[i + 1]).rstrip(":"), first=False) or _bare(tokens[i + 1]) in _AFFILIATION):
            phrase.add(i)  # "Frankfurter Lokal-Humorist", "Komische Oper"
        if _bare(tokens[i]) in ("in", "en", "auf", "i.") and tokens[i] != "I.":  # "I. Fazola" is an initial
            phrase.add(i + 1)  # "In Ukrainian"
    phrase |= _descriptor_indices(tokens)
    return {_bare(t).rstrip(".") for i, t in enumerate(tokens) if _name_like(t) and i not in phrase}


def _name_like(token: str) -> bool:
    """A capitalised word the vocabulary does not know; "d'Alex." counts like "Alex."."""
    shown = re.sub(r"^[dlDL]'", "", token.lstrip("\"'([«"))
    return shown[:1].isupper() and not _known(token)


_WITH_WORDS = {"mit", "with", "w.", "m.", "avec", "av.", "con", "med", "com", "met"}
_CLOSED = re.compile(r"[,;:.)]$")


def _descriptor_indices(tokens: list[str]) -> set[int]:
    """Name-like words that describe the piece or its sound, not a person.

    A segment names a person when a capitalised word stands as a name: in a role
    slot, in a list, or as the subject of the sentence. These shapes do not:
    - two capitalised words that spell one vocabulary word: "Fox Trot";
    - a lone capitalised word that modifies a lowercase genre noun: "Yodle song",
      "Chant duo", "Konkanim goan folk song";
    - a genre or sound noun after "with" when the subject is an unnamed
      ensemble: "Chorus w. Yodle". Any other word there stays a name
      ("Orchestra with Crosby")."""
    bares = [_bare(t).rstrip(".") for t in tokens]
    stop = _AND_WORDS | _WITH_WORDS | _AFFILIATION_LINKS | _POSSESSIVE | _PARTICLES | {"in", "en", "auf"}
    out: set[int] = set()
    for i in range(len(tokens) - 1):
        if not _CLOSED.search(tokens[i]) and tokens[i + 1][:1].isupper() \
                and bares[i] + bares[i + 1] in _DESCRIPTIVE_WORDS:
            out |= {i, i + 1}
    for i, token in enumerate(tokens):
        if i in out or not _name_like(token) or _CLOSED.search(token) or (
                i and _name_like(tokens[i - 1]) and not _CLOSED.search(tokens[i - 1])):
            continue  # only a lone capitalised word: "Jascha Heifetz solo" stays a name
        run = []
        for j in range(i + 1, len(tokens)):
            word = tokens[j].rstrip(",;:.)")
            if not word[:1].islower() or not word.replace("-", "").isalpha() or bares[j] in stop \
                    or _is_role_word(bares[j]):
                break
            run.append(j)
            if _CLOSED.search(tokens[j]):
                break
        if run and (bares[run[-1]] in _GENRE or bares[run[-1]].endswith(("song", "lied", "lieder"))):
            out |= {i, *run}
    for i, token in enumerate(tokens):
        if bares[i] in _GENRE and _name_like(token) and not (i and (tokens[i - 1].endswith(":") or bares[i - 1] in _BY_WORDS or (
                _name_like(tokens[i - 1]) and not _CLOSED.search(tokens[i - 1])) or _is_role_word(bares[i - 1]))) \
                and not (i + 1 < len(tokens) and _name_like(tokens[i + 1]) and not _CLOSED.search(token)):
            out.add(i)  # "Chant, acc. orchestre"; "March" in "Fredric March" stays a name
    for w in range(1, len(tokens)):
        if bares[w] not in _WITH_WORDS and _bare(tokens[w]) not in _WITH_WORDS:
            continue
        before, after = tokens[:w], range(w + 1, len(tokens))
        if any(_name_like(t) for t in before) or not any(_is_ensemble_token(t) for t in before) \
                or any(re.search(r"[,;:]", t) for t in before) or not _generic_ensemble_only(" ".join(before)):
            break
        out |= {k for k in after if _name_like(tokens[k]) and bares[k] in _GENRE}
        break
    return out


# ---------------------------------------------------------------- separators

_LIST_SEP = re.compile(
    r"\s*[,;]\s*(?:(?:and|und|u\.|et|&)\s+)?|\s+[-–—]\s+|\s+(?:&|and|und|u\.|et)\s+")
_NOTE_SEP = re.compile(
    r"\s*[,;]\s*(?:(?:and|und|u\.|et|&)\s+)?|\s+[-–—]\s+|\s+(?:&|and|und|u\.|et|e|y|och|és|a)\s+")
_AND_WORDS = {"&", "and", "und", "u.", "et", "e", "y", "och"}


def _split_list(text: str, pattern: re.Pattern = _LIST_SEP) -> list[tuple[str, str]]:
    """(separator, piece) pairs; the separator is "" for the first piece."""
    out, pos, sep = [], 0, ""
    for m in pattern.finditer(text):
        out.append((sep, text[pos:m.start()]))
        sep, pos = m.group(), m.end()
    out.append((sep, text[pos:]))
    return [(s, p.strip()) for s, p in out if p.strip()]


def _sep_kind(sep: str) -> str:
    s = sep.strip()
    if not s:
        return ""
    if s[0] in ",;":
        return "and" if s[1:].strip() else ","
    if s in "-–—":
        return "-"
    return "and"


_GLUE = "\u0001"  # placeholder for ", " inside one name
_SUFFIX = re.compile(r",\s*((?:Jr|Sr|jun|sen)\.?|II|III|IV)(?![^\W\d_])")
_GIVEN_NAMES = frozenset(
    "franz robert johann carl karl hans fritz josef joseph paul peter richard oscar oskar "
    "emmerich eduard edmund heinrich georg george william john james charles louis ludwig "
    "wilhelm walter otto max leo ralph jerome irving cole harry".split())
# "Surname, Given": one token on each side of a single comma; the right side is
# a known given name or initials.
_INVERTED = re.compile(
    r"[^\s,;&]+,\s*(?:(?:[^\W\d_]\.\s?)+|(?i:" + "|".join(sorted(_GIVEN_NAMES)) + r"))")


def split_authors(text: str) -> list[str]:
    """Split a list of author names ("Glazer - Alstone", "Akst, Lewis & Young").

    Hyphens without spaces separate names only when the whole text is one word
    of three or more parts ("Fowler-Freeman-Stone"); "Seidler-Winkler" and
    "Jean-Pierre Rampal" stay intact. Spanish "y" separates only before a full
    name ("R. de León y M. L. Quiroga"), not in "Villar y Jimenez"."""
    text = text.strip()
    if text and not re.search(r"\s", text) and text.count("-") >= 2:
        return [p for p in text.split("-") if p]
    if _INVERTED.fullmatch(text):
        return [text]       # "Lehár, Franz": one name, surname first
    # A generational suffix after a comma belongs to the name before it.
    text = _SUFFIX.sub(lambda m: _GLUE + m.group(1), text)
    out = []
    for _, piece in _split_list(text):
        out += [p.replace(_GLUE, ", ") for p in
                re.split(r"\s+y\s+(?=[^\W\d_]{1,2}\.\s|\S+\s+\S)", piece) if p.strip()]
    return out


# ------------------------------------------------------------ 245 $c authors

_WORK_MARK = re.compile(r"(?:^|(?<=[\s,;.]))\[(?:[a-z]|\d{1,2})\]\s*|(?:^|(?<=[\s,;]))(?:[a-z]|\d{1,2})\)\s*|(?:^|(?<=[,;])\s*|(?<= - )|(?<= – ))\d{1,2}\.\s+")
_WORDS = r"text|texte|tekst|worte|words|lyrics|paroles"
_MUSIC = r"musik|music|musique|muziek"
_BOTH = re.compile(
    rf"(?i)\b(?P<w1>{_WORDS})\s+(?:und|u\.|&|and|et)\s+(?P<m1>{_MUSIC})\b"
    rf"|\b(?P<m2>{_MUSIC})\s+(?:und|u\.|&|and|et)\s+(?P<w2>{_WORDS})\b")
_BY = r"\s*(?:[:;]|\s(?:von|by|de|di|du)\b|\sv\.|\s(?=d'))\s*"
_AUTHOR_ROLES = (
    # Czech "hudba"/"slova" (music/words), with or without a colon (#163)
    (re.compile(r"(?i)(hudba)(?::\s*|\s+)(?=(?-i:[A-ZÀ-Þ]))"), "composer"),
    (re.compile(r"(?i)(slova|sl\.|text|tekst)(?::\s*|\s+)(?=(?-i:[A-ZÀ-Þ]))"), "lyricist"),
    (re.compile(r"(?i)(par\.|par(?= de\s| d')|paroles fran[cç]aises)(?:\s*:\s*|\s+de\s+|\s+d'|\s+)(?=(?-i:[A-ZÀ-Þ]))"), "lyricist"),
    (re.compile(rf"(?i)((?:deutscher|deutsche|dt\.|d\.) (?:text|tekst|worte)|deutsch){_BY}"), "lyricist"),
    (re.compile(r"(?i)(arrangée? par|arrangt|arrgt\.|arrang\.)(?:\s*:\s*|\s+(?:von|by|de)\s+|\s+)(?=(?-i:[A-ZÀ-Þ]))"), "arranger"),
    # "avec cadenza d'Erika Rokyta", "cadenza by Reinicke": the cadenza's author, no work credit
    (re.compile(r"(?i)((?:avec |with |mit )?(?:la |eigener )?(?:cadenza|cadence|kadenz))"
                r"(?:\s*:\s*|\s+(?:by|par|von|de|di)\s+|\s+d'|\s+)(?=(?-i:[A-ZÀ-Þ]))"), "other"),
    (re.compile(r"(?i)((?:arr\.|arranged|orchestr\.)?\s*for [^,;]+?) by\s+"), "arranger"),
    (re.compile(rf"(?i)({_MUSIC}|musica|composed|komponiert){_BY}"), "composer"),
    (re.compile(r"(?i)(mus\.|muz\.)(?:\s*:|\s+(?:von|by|de|di|du)\b)?\s*"), "composer"),
    (re.compile(rf"(?i)({_WORDS}|parole|versi|libretto|livret|dichtung){_BY}"), "lyricist"),
    (re.compile(r"(?i)(liv\.|lib\.)(?:\s*:|\s+(?:von|by|de|di|du)\b)?\s*"), "lyricist"),
    (re.compile(r"(?i)(arr\.|bearb\.)(?:\s*:|\s+(?:von|by|de)\b)?\s*"), "arranger"),
    (re.compile(r"(?i)(arranged|arrangiert|arrangement|bearbeitet|bearbeitung|fa-burden|faux-bourdon"
                rf"|harmoni[sz]ed|orchestrated|instrumentiert|adapt\.|adapted|musikalische einrichtung|einrichtung){_BY}"),
     "arranger"),
    (re.compile(r"(?i)((?:[\w-]+ )?(?:realized|realised|transcribed)) by\s+"), "arranger"),
    (re.compile(r"(?i)(comp\.|komp\.)\s*(?::|\s(?:by|von)\b)?\s*"), "composer"),
    (re.compile(r"(?i)(orchestr\.|orch\.)\s*(?::|\s(?:by|von)\b)?\s*"), "arranger"),
)
_ADAPTED_FROM = re.compile(
    r"(?i)(adapt\.|adapted|(?:frei )?bearb\.|bearbeitet)\s+(?:from|nach)\s+(.+?)\s+(?:by|v\.|von)\s+(.+)")
_LEADING_BY = re.compile(
    r"(?i:verfa(?:ß|ss)t von|geschrieben von|zusammengestellt von|compiled by|written by|von|by|av|af)\s+|v\.\s+"
    # Italian/French "by" before a full name ("di Ruggiero Leoncavallo"), never a particle ("di Capua")
    r"|(?:di|da|du)\s+(?=[A-ZÀ-Þ][\w'.-]*\s+[A-ZÀ-Þ])")
# "scritta espressamente per il Grammofono": a dedication after the name, not a credit (#163)
_DEDICATION = re.compile(r"(?i)(?:scritt[ao]|compost[ao]|written|composed|écrite?|composée?|geschrieben|komponiert)"
                         r"\s+(?:espressamente|expressly|expressément|eigens|especially|specially)\b")
_LIFE_DATES = re.compile(r"\s*\(\s*\d{4}\s*[-–]\s*(?:\d{2,4})?\s*\)")
_AUTHOR_TITLES = re.compile(r"^(?:(?:Dr|Prof|Professor|Meister)\.?\s+)+")
_NEXT_ROLE = re.compile(rf"(?<=\w\w)\.\s+(?=(?:{_WORDS}|{_MUSIC}|arr|bearb)\b)", re.I)


def _clean_author(name: str) -> str:
    name = re.sub(r"(?<!\w)\[\.\.\.\](?!\w)", "", name)  # "[...]tore" keeps its gap
    name = re.sub(r"\[((?!\.\.\.\])[^\]]*)\]", r"\1", name)
    name = _AUTHOR_TITLES.sub("", _LIFE_DATES.sub("", name).strip())
    name = re.sub(r"\s+", " ", name).strip(" ,;:")
    # A name needs a word of two letters or more: "F." after "[...]" is not a name.
    return name if re.search(r"[^\W\d_]{2}", name) else ""


def _author_sentence_end(m: re.Match) -> str:
    """A period after a full word ends a name ("Loewe. Th. Fontane"); "Heinr. Strecker" is an abbreviation."""
    word = m.group(1)
    full = len(word) >= 4 and (word[-1].lower() in "aeiouyäöü" or len(word) >= 7)
    return f"{word}, " if full and word.lower() not in _ABBREVIATIONS else m.group(0)


_AUTHOR_TERMS = frozenset({"composer", "lyricist", "arranger"})
# An unread phrase glued to a name ("F. Blanche, arrangement J. Tritsch", "Kompositionen: Lilly Dürre"):
# when the line split into several credits, keeping it whole is the safer reading (#163).
_GLUE_BY = frozenset({"by", "von", "v.", "par", "av", "af", "door"})
_ROLE_STEM = re.compile(r"(?i)(?:adap|arr|bearb|trad|transcr|orch|harm|instr|kompos|compos)\w*\.?")


def _glued(name: str) -> bool:
    if ": " in name:
        return True
    _, sep, rest = name.partition(", ")
    return bool(sep) and rest[:1].islower() and any(
        _bare(t) in _PHRASE_WORDS | _GLUE_BY or _is_role_word(_bare(t)) or _ROLE_STEM.fullmatch(t) for t in rest.split())


def parse_responsibility(text: str) -> list[PersonCredit]:
    """Authors from one 245 $c. Role prefixes ("Musik:", "paroles de") give
    composer/lyricist/arranger; without one the credit is an `author`."""
    work = _WORK_MARK.sub(", ", text.strip())
    both: list[tuple[str, str]] = []

    def protect(m: re.Match) -> str:
        both.append((m.group("m1") or m.group("m2"), m.group("w1") or m.group("w2")))
        return f"\x01{len(both) - 1}\x01"

    work = _NEXT_ROLE.sub(", ", _BOTH.sub(protect, work))
    # "Karl Loewe. Th. Fontane": a sentence end after a full word separates two authors
    work = re.sub(r"\b([^\W\d_]+)\.\s+(?=[A-ZÄÖÜ])", _author_sentence_end, work)
    credits: list[PersonCredit] = []

    def add(name: str, roles: list[tuple[str | None, str]]) -> None:
        name = _clean_author(re.sub(r"\x01(\d+)\x01", lambda m: " und ".join(both[int(m.group(1))]), name))
        for word, category in roles:
            if name:
                credits.append(PersonCredit(name, role=word, role_category=category,
                                            role_term=category if category in _AUTHOR_TERMS else None,
                                            source_text=text))

    sticky: list[tuple[str | None, str]] | None = None
    pieces = _split_list(work)
    covered = text
    for n, (sep, piece) in enumerate(pieces):
        if sep.strip().casefold() not in _AND_WORDS:
            sticky = None
        if n and _DEDICATION.match(piece):
            covered = covered.replace(piece, " ")  # the coverage check skips it; source_text keeps it
            continue
        if n and _bare(piece) in _PLACES and " " not in piece:
            continue  # "arrangiert von Schmidt, Köln"
        m = re.match(rf"\x01(\d+)\x01(?:{_BY})?", piece)
        if m:
            music, words = both[int(m.group(1))]
            sticky = [(music, "composer"), (words, "lyricist")]
            add(piece[m.end():], sticky)
            continue
        m = _ADAPTED_FROM.fullmatch(piece)
        if m:
            add(m.group(2), [(None, "author")])
            add(m.group(3), [(m.group(1), "arranger")])
            continue
        roles = sticky
        for pattern, category in _AUTHOR_ROLES:
            m = pattern.match(piece)
            if m:
                roles = sticky = [(m.group(1), category)]
                piece = piece[m.end():]
                break
        m = _LEADING_BY.match(piece)
        if m:
            piece = piece[m.end():]
        if credits and re.fullmatch(r"(?i)jr\.?|jun\.|sen\.|sr\.", piece):
            credits[-1].name_as_credited += ", " + piece  # "Moar, jr."
            continue
        if credits and piece[:1].islower() and piece.split()[0] not in _PARTICLES and roles is None:
            for c in credits[-1:]:
                c.name_as_credited += ", " + piece  # "Ecole parisienne, milieu du XIIIe siècle"
            continue
        for name in split_authors(piece) if " y " in piece else [piece]:
            add(name, roles or [(None, "author")])
    if uncovered_words(covered, credits, "245c") or (len(credits) > 1 and any(
            _glued(c.name_as_credited) for c in credits)):
        name = _clean_author(text)  # an author line we could not read: keep it whole
        return [PersonCredit(name, role_category="author", source_text=text)] if name else []
    return credits


# ---------------------------------------------------------- 500 $a sentences

def _is_abbreviation(word: str) -> bool:
    w = word.lstrip("(\"'")
    if not w or "\x00" in w:
        return False
    if "." in w or (len(w) <= 2 and w.isalpha()) or (w.isdigit() and len(w) <= 2):
        return True
    if w.casefold() in _ABBREVIATIONS or w.lower() in _ABBREVIATIONS or _lookup(w + ".") or _is_ensemble_token(w + "."):
        return True  # "Sopr.", "Dir.", "Orch.", "Acomp."
    return False


def _complete_word(word: str) -> bool:
    bare = _bare(word)
    return bool(_lookup(bare) or bare in _COMMON_WORDS
                or _is_ensemble_token(bare))


_PIECE_EDGE = re.compile(r"[,;:]|\s[-–&]\s|\s(?:und|and|u\.|et|mit|with)\s")


def _unknown_short(word: str) -> bool:
    """"Herm.", "Wilh.", "Capt.", "Bayr.": a short capitalised word the vocabulary does not know."""
    return word.isalpha() and word[:1].isupper() and len(word) <= 5 and not _complete_word(word)


def _sentences(text: str) -> list[str]:
    """Split at sentence ends, keeping abbreviations ("Sopr.", "Dir.", "W.", "Herm.") intact.

    A short unknown word before the period is an abbreviation when the name piece
    it closes or the piece it opens would otherwise be a single word."""
    out, start = [], 0
    for m in re.finditer(r"\.\s+", text):
        before = text[start:m.start()].split()
        nxt = text[m.end():m.end() + 1]
        if not before or not (nxt.isupper() or nxt in "\"'«(\x00"):
            continue
        word = re.sub(r"^[dlDL]'", "", before[-1])  # "d'Alex. Cellier"
        if _is_abbreviation(word) or (word[:1].islower() and word.isalpha() and not _complete_word(word)):
            continue
        # "Kapellmeister Siegfr. Mitlacher": a long abbreviated given name right after a title
        if len(before) > 1 and word[:1].isupper() and word.isalpha() and not _complete_word(word) \
                and not before[-2].endswith(",") and _lookup(_bare(before[-2]).rstrip(":")):
            tail = re.split(r"\.\s+(?=[A-ZÀ-Þ])", _PIECE_EDGE.split(text[m.end():])[0])[0].split()
            if len(tail) == 1 and not _known(tail[0]):
                continue
        if _unknown_short(word):
            head = _PIECE_EDGE.split(text[start:m.start()])[-1].split()
            tail = re.split(r"\.\s+(?=[A-ZÀ-Þ])", _PIECE_EDGE.split(text[m.end():])[0])[0].split()
            # "Frieda Hempel und Herm. Jadlowker", "Capt. Glenn Miller", "Von Frl. Marg. Wiedecke u. ..."
            labelled = text[start:m.start()].rstrip().rsplit(None, 1)[0].endswith(":") if len(before) > 1 else False
            if labelled and not re.match(r"\s*(?:\S+\s+){0,2}\S+:", text[m.end():]):
                continue  # "Piano: Herm. D. Koppel"; but "Guitar: Bryan. Bass: Bernstein" splits
            alone = not labelled and (not any(_lookup(t.rstrip(":")) for t in head[:-1])
                     and len([t for t in head if not _known(t) or t == word]) == 1)
            if alone or (len(tail) == 1 and (not _known(tail[0]) or _bare(tail[0]) in _AFFILIATION | _PLACES)):
                continue
        out.append(text[start:m.start()])
        start = m.end()
    out.append(text[start:])
    last = out[-1].rstrip()
    if last.endswith(".") and last.split() and not _is_abbreviation(last.split()[-1][:-1]):
        out[-1] = last[:-1]
    return [s.strip() for s in out if s.strip()]


# --------------------------------------------------------------- 500 $a pieces

def _slot_name(token: str) -> bool:
    """A capitalised vocabulary word that reads as a surname in a role slot ("March", "Song")."""
    bare = _bare(token)
    return token[:1].isupper() and len(_LETTER.findall(bare)) >= 3 and bare.rstrip(".") not in _ABBREVIATIONS \
        and not ({bare, bare.rstrip(".")} & (_NATIONALITY - _GENRE - {"march", "waltz", "rumba", "bolero"}
                                            | _PLACES | _ARTICLES | _GENERIC)) \
        and not _is_ensemble_token(token) and not _lookup(bare) and not NOT_PERFORMER.search(bare)


def _possessive(text: str) -> bool:
    """"seinem Jazz-Symphonikern", "s. Solisten", "la sua orchestra": the person's own band, unnamed."""
    tokens = [t for t in text.split() if _bare(t) not in ("la", "il", "le")]
    return bool(tokens) and _bare(tokens[0]) in _POSSESSIVE and tokens[0] != "S."


def _ensemble_count(text: str) -> int:
    return sum(_is_ensemble_token(t) for t in _PLACEHOLDER.sub(" ", text).split())


def _generic_part(part: str) -> bool:
    if part.endswith("s") and len(part) > 5 and _generic_part(part[:-1]):
        return True  # a German linking "s": "Gesangs-quartett"
    return (part in _GENERIC or part in _ATTR or part in _NATIONALITY or part in _ENSEMBLE_WORDS
            or part in _PARTICLES or part.endswith(_DESCRIPTOR_SUFFIXES) or _is_role_word(part))


def _named_ensemble(text: str) -> bool:
    """True if the ensemble phrase carries a name ("Odeon-Orchester"), False for a
    generic one ("Großes Sinfonie-Orchester", "his Band") or a description
    ("Englands greatest strict tempo band")."""
    if _possessive(text):
        return False
    if re.search(r'"[^"]+"', text):
        return True
    named = False
    for token in text.split():
        bare = _bare(token)
        if bare in _POSSESSIVE:
            return False
        shown = re.sub(r"^[ldLD]'", "", token.strip(",;:\"'()"))
        for part in (p for p in bare.split("-") if p):
            if _generic_part(part) or re.fullmatch(r"[\d.]+", part):
                continue
            stem = next((part[:-len(s)] for s in _ENSEMBLE_SUFFIXES
                         if part.endswith(s) and len(part) >= len(s) + 4), None)
            if stem is not None:
                named |= not _generic_part(stem)
                continue
            if shown[:1].isupper():
                named = True
            else:
                return False
    return named


def _generic_ensemble_only(text: str) -> bool:
    tokens = text.split()
    return bool(tokens) and (text.endswith("-") or (
        any(_is_ensemble_token(t) for t in tokens)
        and all(all(_generic_part(p) for p in _bare(t).split("-") if p) for t in tokens)))


def _token_kind(token: str, previous: str = "") -> str:
    bare = _bare(token)
    if _bare(previous) in ("in", "en", "auf", "i.") and previous != "I." and token[:1].isupper():
        return "attr"  # "In Spanish", "Tenor in Danish"
    if not bare or bare in _ATTR or bare in _GENERIC or bare in _NATIONALITY or bare in _PLACES:
        return "attr"
    if bare.endswith(_DESCRIPTOR_SUFFIXES):
        return "attr"
    if token[:1].islower() and re.fullmatch(r"\w+is?ch(?:e|em|en|er|es)?", bare):
        return "attr"  # "englischem", "argentinisches"
    if _is_role_word(bare):
        return "role"
    if bare in _PARTICLES:
        return "particle"
    if re.search(r"\d", bare):
        return "other"
    return "name" if token.lstrip("\"'(«")[:1].isupper() else "other"


def _cut_affiliation(tokens: list[str]) -> list[str]:
    """Drop "von der Großen Oper St. Petersburg", "de l'Opéra-Comique", "Staatsoper Berlin"."""
    for i, token in enumerate(tokens):
        if any(p in _AFFILIATION for p in _bare(token).split("-")):
            k = i
            while k > 1 and tokens[k - 1].endswith(".") and tokens[k - 1][:1].isupper():
                k -= 1  # abbreviated adjectives: "der Evang. Luth. Kirche"
            for j in range(k - 1, max(k - 4, 0) - 1, -1):
                if tokens[j].casefold() in _AFFILIATION_LINKS:
                    if all(t[:1].isupper() for t in tokens[j + 1:k]):
                        k = j + 1  # adjectives: "der Großen Oper", "de Koninklyke Vlaamsche Opera"
                    break
            while k > 0 and tokens[k - 1].casefold() in _AFFILIATION_LINKS:
                k -= 1
            if 0 < k <= 2 and all(re.search(r"(?:e|es|en|er)$", t) and t[:1].isupper() for t in tokens[:k]) \
                    and not any(t.casefold() in _AFFILIATION_LINKS for t in tokens[:i]):
                k = 0  # "Komische Oper Berlin", "Städtische Oper"
            return tokens[:k]
    return tokens


def _take_role(text: str) -> tuple[_Role | None, str, bool, str | None]:
    """Consume leading role words and titles: (role, rest, had colon, unknown label)."""
    tokens = text.split()
    role, i, colon_seen = None, 0, False
    while i < len(tokens):
        for n in (5, 4, 3, 2, 1):
            if i + n > len(tokens):
                continue
            phrase = " ".join(tokens[i:i + n])
            colon = phrase.endswith(":")
            hit = _lookup(phrase.rstrip(":"), colon, first=i == 0 or (role is not None and n == 1))
            if hit:
                if hit[0] and (role is None or role.category == "performer"):
                    role = _Role(phrase.rstrip(":"), hit[0], hit[1])
                colon_seen |= colon
                i += n
                break
        else:
            # "Kgl. Bayr. Kammersänger", "Kgl. Preussische Kammersängerin": a modifier before a role word.
            if i + 1 < len(tokens) and (tokens[i] in ("des", "der", "dem", "den", "by") or (
                    (tokens[i][:1].isupper() or re.fullmatch(r"\w+is?ch(?:e|em|en|er|es)?", tokens[i]))
                    and (tokens[i].endswith(("e", "er")) or (
                        tokens[i].endswith(".") and _known(tokens[i]))))) \
                    and _lookup(tokens[i + 1].rstrip(":"), first=False):
                i += 1
                continue
            break
    rest = tokens[i:]
    label = None
    for k, t in enumerate(rest[:4]):
        if t.endswith(":"):
            label = " ".join(rest[:k + 1])[:-1]
            break
    return role, " ".join(rest), colon_seen, label


# ------------------------------------------------------------ 500 $a parser

_WITH = r"(?i:mit|with|avec|med)|con|com|met|se|w\.|m\.|av\."
_ROLE_AHEAD = (r"(?i:sous la direction de|under the direction of|conducted by|cond\."
               r"|(?:unter|unt\.) (?:der |d\. )?leit(?:ung|g?\.)|dirigiert von|diretta da|diretto da|diretti da"
               r"|dirigida por|dirigido por|onder leiding van"
               r"|sob a regencia de|unt\. persönl\. leit|unter (?!(?:der|dem|den|mitwirkung|leitung)\b)(?=[A-ZÄÖÜ]))[\s:]?"
               r"|(?:Dir|Dirig|Dirigent|Leitung|Direction|Cond|Ltg|Leitg|Conductor)\.?:"
               r"|(?:Direc|Dir|Ltg|Leitg|Mtro|M\.o)\.\s|am (?i:[\w-]*(?:flügel|klavier|orgel))\b"
               r"|(?i:accompanied by)\s")  # not "accompaniment by": "piano accompaniment by X" is one role
_SUBSPLIT = re.compile(
    rf"(?:^|\s+)(?P<with>{_WITH})\s+|\s+(?=(?:{_ROLE_AHEAD}))|\s+(?P<conducts>dirigiert|conducting|dirige)\s+(?!von\b)")
_WITH_PAREN = re.compile(r"(?i)(?:with|mit|avec|con)\s+")


def _subpieces(kind: str, piece: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    for m in _SUBSPLIT.finditer(piece):
        out.append((kind, piece[pos:m.start()]))
        kind = "with" if m.group("with") else "conducts" if m.group("conducts") else "ahead"  # a role phrase follows
        pos = m.end()
    out.append((kind, piece[pos:]))
    return [(k, p.strip()) for k, p in out if p.strip() or k == "with"]


class _Unreadable(Exception):
    pass


class _Segment:
    """Parse state for one sentence of a note."""

    def __init__(self, text: str, parens: list[str], note_ensembles: int, note: str = ""):
        self.note = note
        self.descriptors = _descriptor_words(text, parens)
        self.text, self.parens, self.note_ensembles = text, parens, note_ensembles
        self.credits: list[PersonCredit] = []
        self.mode = "normal"
        self.sticky: _Role | None = None
        self.pending: list[PersonCredit] = []
        self.last: str | None = None

    def restore(self, text: str) -> str:
        return _PLACEHOLDER.sub(lambda m: f"({self.parens[int(m.group(1))]})", text)

    def add(self, name: str, role: _Role | None, category: str | None = None) -> PersonCredit:
        credit = PersonCredit(name, role=role.word if role else None,
                              role_category=category or (role.category if role else "performer"),
                              role_term=None if category else (role.term if role else None))
        self.credits.append(credit)
        return credit

    def parse(self) -> list[PersonCredit]:
        merged: list[tuple[str, str]] = []
        for sep, piece in _split_list(self.text, _NOTE_SEP):
            if merged and _sep_kind(sep) == "and" and _generic_ensemble_only(_PLACEHOLDER.sub("", merged[-1][1])) \
                    and _ensemble_count(piece):
                merged[-1] = (merged[-1][0], merged[-1][1] + sep + piece)  # "Chœur et orchestre de ..."
            else:
                merged.append((sep, piece))
        for sep, piece in merged:
            for kind, sub in _subpieces(_sep_kind(sep), piece):
                self.piece(kind, sub)
        return self.credits

    def apply(self, role: _Role, credits: list[PersonCredit]) -> None:
        """A trailing role fills in or refines a credit's role, never contradicts it:
        "Chanté par M. Lestelly, baryton" refines voice to baritone, but in
        "Kammersänger X und Y, Violine" the violin is Y's only."""
        for c in credits:
            if c.role_category == "performer" or (
                    c.role_category == role.category and c.role_term in (None, "voice")):
                c.role, c.role_category, c.role_term = role.word, role.category, role.term

    def piece(self, kind: str, raw: str) -> None:
        if kind == "conducts" and self.pending:
            self.apply(_Role("conducting", "conductor", "conductor"), self.pending[-1:])
        if kind == "with":
            self.mode, self.sticky = "with", None
        paren_ids = [int(i) for i in _PLACEHOLDER.findall(raw)]
        core = _PLACEHOLDER.sub(" ", raw).strip()
        core = re.sub(r"^\d{1,2}\.\s+", "", core)  # "1. Violine"
        core = re.sub(r"\s+", " ", _LEADING_ARTICLE.sub("", core)).strip()
        if not core:
            for i in paren_ids:
                self.paren(i, None)
            return
        role, rest, colon, label = _take_role(core)
        rest = _LEADING_ARTICLE.sub("", rest)  # "Exécuté par le New Yorker Band"
        if role and rest and not colon and kind == "-" and role.word.endswith(".") \
                and role.category in ("vocal", "instrumental") and self.pending and self.pending[-1].role is None:
            self.apply(role, self.pending[-1:])  # "Apollo Granforte - bar. Hilda Monti - sop."
            self.pending, role = [], None
        if label is not None:
            self.labelled(kind, label, rest[len(label) + 1:].strip(), paren_ids)
            return
        if role and role.category == "ensemble" and rest and not _ensemble_count(rest):
            role = None  # "Kapelle: Walter Raatzke" names the leader
        if (role and role.category == "ensemble") or _ensemble_count(rest) or _possessive(rest):
            self.ensemble(rest, paren_ids)
            return
        tokens = _cut_affiliation(rest.split())
        if rest and not tokens:
            if role:
                self.role_only(kind, role, colon, rest="")
            return  # affiliation such as "Staatsoper Berlin"
        if not role and kind == "," and self.last == "ensemble" and len(tokens) <= 2 \
                and not any(re.fullmatch(r"[A-ZÄÖÜ]\.", t) for t in tokens) \
                and (len(tokens) == 1 or all(_known(t) for t in tokens) or not tokens[1][:1].isupper()):
            self.credits[-1].name_as_credited += ", " + self.restore(raw)  # "Odeon-Orchester, Berlin"
            return
        kinds = ["attr" if _bare(t) in self.descriptors else _token_kind(t, tokens[k - 1] if k else "")
                 for k, t in enumerate(tokens)]
        if role and role.category not in ("ensemble", None) and (colon or role.word.split()[-1].casefold() in _BY_WORDS):
            # A role slot names someone: "Piano: March", "Vocal chorus by Carol" - not a language or a place.
            kinds = ["name" if k == "attr" and _slot_name(t) else k for t, k in zip(tokens, kinds)]
        if "name" not in kinds:
            if role:
                self.role_only(kind, role, colon, rest=" ".join(tokens))
            for i in paren_ids:
                self.paren(i, None)
            return
        if "other" in kinds:
            raise _Unreadable
        while len(tokens) > 1 and "name" in kinds[1:] and self.leading_descriptor(tokens[0])                 and (_name_like(tokens[1]) or self.leading_descriptor(tokens[1]) or _bare(tokens[1]) in _BY_WORDS):
            tokens, kinds = tokens[1:], kinds[1:]  # "Okarina-Duo Kerschbaumer", "Chant duo Kark"
            if len(tokens) > 1 and _bare(tokens[0]) in _BY_WORDS:
                tokens, kinds = tokens[1:], kinds[1:]  # "Comedy duologue by Jimmy O'Dea"
        if tokens[0] == "M." and len(tokens) >= 2 and not re.fullmatch(r"\w{1,2}\.", tokens[1]) \
                and _FRENCH.search(self.note):
            tokens = tokens[1:]  # "M. Lestelly", "M. Richard Tauber": Monsieur
        while len(tokens) > 1 and tokens[-1] in ("a", "az", "e", "y", "u", "und", "and", "&"):
            tokens = tokens[:-1]  # "Kalmár József a": a trailing article or conjunction
        name = " ".join(tokens).strip(" ,;:")
        if not role and len(tokens) == 1:
            if all(_known(t) for t in tokens):
                return  # a place after a name: "Alfred Jerger, Staatsoper, Wien"
            if kind == "," and self.last == "person" and self.credits and (
                    len(self.credits[-1].name_as_credited.split()) > 1 or (self.credits[-1].role and not paren_ids)):
                raise _Unreadable  # "Arnold Müller, Naefels", "X, Tenor, Mannheim": a place or a second surname?
            if self.mode == "with":
                raise _Unreadable  # "mit Orchester, Weimar", "u. s. Solisten (CSR)": not a person
        if not role and kind == "," and self.last == "generic":
            raise _Unreadable  # "Tiroler Musik-Kapelle, Hall i. Tirol": a place or the band's name?
        if not role and not self.sticky and tokens[0].casefold() in _ARTICLES and tokens[0][:1].isupper() \
                and self.note_ensembles > _ensemble_count(core):
            self.add(name, None, "ensemble")  # "Die Lustigen Jungs. Orchester Fred Hermann"
            self.last, self.pending, self.sticky = "ensemble", [], None
            return
        if role and (colon or " " in role.word):
            self.sticky = role  # "Gesang: A, B", "Sung by A and B"; not a title like "Kammersänger"
        credit = self.add(name, role or self.sticky)
        self.pending.append(credit)
        self.last = "person"
        for i in paren_ids:
            self.paren(i, credit)

    def leading_descriptor(self, token: str) -> bool:
        """"Okarina-Duo", "Chant duo", "Solo": a genre or group word in front of a name, never a place."""
        bare = _bare(token)
        return len(_LETTER.findall(bare)) >= 3 and bare not in _PLACES and (
            bare in self.descriptors or (bare in _GENRE and token[:1].islower()) or bare.endswith(_DESCRIPTOR_SUFFIXES)
            or (_is_ensemble_token(token) and bare not in _GENERIC) or ("-" in bare and bare.split("-")[-1] in _GENRE))

    def labelled(self, kind: str, label: str, rest: str, paren_ids: list[int]) -> None:
        """"Das Winterthurer Streichquartett: Peter Rybar, ..." - an ensemble label before its members."""
        if not _ensemble_count(label):
            role, after, _, _ = _take_role(rest)
            if role and not after and all(_token_kind(t) in ("name", "particle") for t in label.split()):
                self.add(label, role)  # "Bernie Leighton: harpsichord"
                self.last = "person"
                return
            raise _Unreadable  # "Conférence: Paul Nikolaus"
        self.ensemble(_LEADING_ARTICLE.sub("", label) if not label[:1].isupper() else label, [])
        self.last = "label"
        if rest:
            self.piece(kind if kind != "," else "", rest + "".join(f" \x00{i}\x00" for i in paren_ids))

    def role_only(self, kind: str, role: _Role, colon: bool, rest: str) -> None:
        if role.category == "ensemble":
            return
        if colon and not rest:
            self.sticky = role  # "Gesang:" before the names
        elif self.pending and kind in (",", "-", "paren", "ahead"):
            self.apply(role, self.pending)  # "Beniamino Gigli, tenor"
            self.pending, self.last = [], "person"

    def ensemble(self, rest: str, paren_ids: list[int]) -> None:
        self.pending, self.sticky = [], None
        named = bool(rest) and _named_ensemble(rest)
        inner = []  # parentheses that name people: "(vocalist: Peggy Lee)", "(Hank Jones, piano; ...)"
        name = rest
        for i in paren_ids:
            content = self.parens[i].strip()
            if YEAR.search(content):
                continue
            if _WITH_PAREN.match(content) or (_significant(content) and not _DESCRIPTION.match(content) and (
                    not named or ";" in content or _has_role_word(content))):
                inner.append(i)
            elif named:
                name += f" ({content})"  # "The Radio Philharmonic Orchestra (Hilversum)"
        if named:
            words = name.split()
            while len(words) > 1 and words[0][:1].islower() and _bare(words[0]) in _GENERIC                     and not _bare(words[0]).startswith(("memb", "mitgl")):
                words = words[1:]
            self.add(" ".join(words), None, "ensemble")
            self.last = "ensemble"
        else:
            self.last = "generic"
        for i in inner:
            content = self.parens[i].strip()
            m = _WITH_PAREN.match(content)
            self.sub_text(content[m.end():] if m else content, "with" if m else "")

    def sub_text(self, text: str, kind: str = "") -> None:
        """Parse a parenthesised list as pieces of this sentence."""
        for n, (sep, piece) in enumerate(_split_list(text, _NOTE_SEP)):
            for sub_kind, sub in _subpieces(_sep_kind(sep) if n else kind, piece):
                self.piece(sub_kind, sub)

    def paren(self, index: int, credit: PersonCredit | None) -> None:
        content = re.sub(r"^\d{1,2}\.\s+", "", self.parens[index].strip())  # "(2. Cello)"
        if YEAR.search(content):
            return  # "(1876-1949)", "(b. 1888)"
        m = _WITH_PAREN.match(content)
        if m:
            self.sub_text(content[m.end():], "with")  # "(with vocal chorus by Jack Payne)"
            return
        role, rest, _, _ = _take_role(content)
        if role and not rest and role.category != "ensemble":
            if credit:
                self.apply(role, [credit])  # "Gré Brouwenstijn (sopr.)"
                self.pending = [c for c in self.pending if c is not credit]
            else:
                self.role_only("paren", role, False, "")
        elif credit and _significant(content):
            credit.name_as_credited += f" ({content})"  # "D. Antonio Pozo (Muchoelo)": keep, don't guess
        elif not credit and _significant(content):
            self.sub_text(content, "paren")  # "(Piano accomp. played by Percy Kahn)"


# "his B.B.C. Dance Orchestra (of Mecca Dancing ...)", "seinem Tanz-Orchester vom Mayfair-Hotel":
# the leader's own band; its description is not a name.
_POSSESSIVE_PHRASE = re.compile(
    r"(?<!\w)(?:s\.|(?i:sein\w*|his|her|their|ihr\w*)|son|sa|ses|sua|suo|sue|sus|su|svým|svou)\s"
    r"[^,;()\x00]*")
# "(of Mecca Dancing from the Lyceum, London)": a description, not a list of people.
_DESCRIPTION = re.compile(r"(?i)(?:of|from|at|vom|aus|du|de la|del|in|im)\s")


def _name_words(credits: list[PersonCredit]) -> set[str]:
    return {_bare(t).rstrip(".") for c in credits for t in c.name_as_credited.split()}


def _sentence_text(sentence: str, parens: list[str]) -> str:
    """The sentence as the coverage check reads it: dates in parentheses and a leader's own band dropped."""
    sentence = _POSSESSIVE_PHRASE.sub(" ", sentence)
    return _PLACEHOLDER.sub(
        lambda m: "" if YEAR.search(parens[int(m.group(1))]) or _DESCRIPTION.match(parens[int(m.group(1))])
        else f" ({parens[int(m.group(1))]}) ", sentence)


def _sentence_words(sentence: str, parens: list[str]) -> set[str]:
    """Name-like words of one sentence; dates in parentheses and a leader's own band don't count."""
    return _significant(_sentence_text(sentence, parens))


def _descriptor_words(sentence: str, parens: list[str]) -> set[str]:
    tokens = _sentence_text(sentence, parens).split()
    return {_bare(tokens[i]) for i in _descriptor_indices(tokens)}


def _prepare_note(text: str) -> tuple[str, list[str]]:
    work = re.sub(r"\s*\[\.\.\.\]", "", text.strip())
    work = re.sub(r"\s*\[[^\]]*(?:\d{4}|veröff|vgl|sic)[^\]]*\]", "", work, flags=re.I)  # editorial notes
    work = re.sub(r"(?:^|(?<=[,;.]))\s*\[[a-z\d]\]\s*", " ", work).strip()  # "[a] ..., [b] ..."
    work = re.sub(r"\[([^\]]*)\]", r"\1", work)
    work = re.sub(r"(?i)\bk\.\s*u\.\s*k\.", "K.u.K.", work)
    work = re.sub(r"(?<!\S)u\.(?=\S)", "u. ", work)
    work = re.sub(r"(?<=[^\W\d_]{2}):(?=[^\W\d_])", ": ", work)  # "Gesang:Herta Berlo"
    work = re.sub(r"(?i)\b(direction) d'(?=[A-ZÀ-Þ])", r"\1 de ", work)  # "sous la direction d'Alex. Cellier"
    work = _OBJECT_YEAR.sub("", work)
    parens: list[str] = []

    def protect(m: re.Match) -> str:
        parens.append(m.group(1))
        return f"\x00{len(parens) - 1}\x00"

    return re.sub(r"\(([^()]*)\)", protect, work), parens


def _performer_sentences(work: str, parens: list[str]) -> list[str]:
    """Sentences of a note, without those about the recording itself (dates, sources)."""
    out = []
    for sentence in _sentences(work):
        m = _PLACEHOLDER.fullmatch(sentence.strip())
        plain = parens[int(m.group(1))] if m else _PLACEHOLDER.sub(" ", sentence)
        if not NOT_PERFORMER.search(plain) and not YEAR.search(plain):
            out.append(sentence)
    return out


_INITIAL_PAIR = re.compile(r"(?<![\w.'])([A-ZÄÖÜÀ-Þ])\.\s+([^\W\d_][\w'-]*)")


def _lost_initials(text: str, credits: list[PersonCredit], note: str = "") -> set[str]:
    """Initials before a surname ("M. Sheridan", "V. Scotto") that no credit name keeps."""
    names = [re.sub(r"\s+", " ", c.name_as_credited) for c in credits]
    lost = set()
    for m in _INITIAL_PAIR.finditer(text):
        if not _name_like(m.group(2)) or (m.group(1) == "M" and _FRENCH.search(note or text)):
            continue  # "M. Lestelly": Monsieur in a French note
        if not any(f"{m.group(1)}. {m.group(2)}" in n for n in names):
            lost.add(f"{m.group(1)}.")
    return lost


def uncovered_words(text: str, credits: list[PersonCredit], field: str = "500a") -> set[str]:
    """Name-like words and initials of a line that appear in no credit name; empty when nothing vanished."""
    if field == "245c":
        plain = re.sub(r"\[\.\.\.\]|\b(?:[a-z]|\d{1,2})\)", " ", text)
        return (_significant(plain) - _name_words(credits)) | _lost_initials(plain, credits)
    work, parens = _prepare_note(text)
    words: set[str] = set()
    for sentence in _performer_sentences(work, parens):
        words |= _sentence_words(sentence, parens) | _lost_initials(_sentence_text(sentence, parens), credits, text)
    return words - _name_words(credits)


_BY_PREFIX = re.compile(
    r"^(?i:par|por|von|av|af|door|exécuté par|exécutée par|interprété par|gespielt von(?: der| dem)?|gespielt vom|played by"
    r"|vorgetragen von)\s+(?:(?:le|la|les|der|die|das|the)\s+)?")


def _strip_role_phrase(text: str) -> str:
    """"Gesungen von Elisabeth van Endert, ..." -> "Elisabeth van Endert, ...": a leading role
    phrase directly followed by a capitalised word; nothing else is removed."""
    tokens = text.split()
    for n in (4, 3, 2, 1):
        if n < len(tokens) and role_word(" ".join(tokens[:n])) and tokens[n][:1].isupper() \
                and not tokens[n - 1].endswith(":"):
            return " ".join(tokens[n:])
    return text


# Tail of "Accompagnement d'orchestre ..." kept in front of an ensemble credit (#355).
# Only lowercase "d'": "D'Grinzinger" and "L'Orchestre ..." are real names.
_LEFTOVER_D = re.compile(
    r"^d['’]\s*(?=(?:orch\.|orch\b|orchest|chœur|choeur|chor\b|chöre|ensemble|harmonie|fanfare|orgue|quatuor|quintette|trio\b))", re.I)


def parse_note(text: str) -> list[PersonCredit]:
    """Performers from one 500 $a note. Notes about the recording itself (dates,
    sources) are dropped per sentence; attributes (language, accompaniment,
    voice without a name) give no credit."""
    work, parens = _prepare_note(text)
    note_ensembles = _ensemble_count(work)
    credits: list[PersonCredit] = []
    for sentence in _performer_sentences(work, parens):
        segment = _Segment(sentence, parens, note_ensembles, text)
        try:
            found = segment.parse()
            if _sentence_words(sentence, parens) - _name_words(found) \
                    or _lost_initials(_sentence_text(sentence, parens), found, text):
                raise _Unreadable  # a name or an initial would vanish: keep the sentence whole
            credits += found
        except _Unreadable:
            whole = segment.restore(sentence)
            # Keep the sentence whole only if it names someone: "Ch. femme av. orch." or
            # "Konkanim goan folk song" have no name-like word and are attributes.
            if _LETTER.search(whole) and _sentence_words(sentence, parens):
                name = _strip_role_phrase(_BY_PREFIX.sub("", whole))
                while name.split() and name[:1].islower() and _known(name.split()[0]):
                    name = name.split(None, 1)[1] if " " in name else ""  # "Gespielt vom ehem. ..."
                if _sentence_words(name, []) != _sentence_words(whole, []) or not name[:1].isupper():
                    name = whole  # stripping must never lose a name
                credits.append(PersonCredit(name, role_category="performer"))
    if any(c.role_category == "instrumental" for c in credits):
        for c in credits:  # "Baß:" in a list of instruments is the double bass
            if c.role_term == "bass" and c.role and c.role.casefold() in ("bass", "baß"):
                c.role_category, c.role_term = "instrumental", "double-bass"
    for c in credits:
        c.source_text = text
        if c.name_as_credited.startswith(("d'", "d’")):
            rest = _LEFTOVER_D.sub("", c.name_as_credited)
            if rest != c.name_as_credited:
                c.name_as_credited = rest[:1].upper() + rest[1:]
    return credits

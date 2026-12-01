"""Parse DNB credit lines into names and roles.

245 $c (statement of responsibility) names the authors of the work; 500 $a notes
name performers in free text, in German, English, Italian, French and Dutch.
Precision first: a segment the parser cannot read is kept whole as one
`performer` credit instead of guessing names from it. Every credit keeps the
line it came from in `source_text`.
"""

import re
from typing import NamedTuple

from catalogue.importers.model import PersonCredit


class _Role(NamedTuple):
    word: str  # as written in the line
    category: str
    term: str | None


# ---------------------------------------------------------------- separators

_LIST_SEP = re.compile(
    r"\s*[,;]\s*(?:(?:and|und|u\.|et|&)\s+)?|\s+[-–—]\s+|\s+(?:&|and|und|u\.|et)\s+")
_AND_WORDS = {"&", "and", "und", "u.", "et"}


def _split_list(text: str) -> list[tuple[str, str]]:
    """(separator, piece) pairs; the separator is "" for the first piece."""
    out, pos, sep = [], 0, ""
    for m in _LIST_SEP.finditer(text):
        out.append((sep, text[pos:m.start()]))
        sep, pos = m.group(), m.end()
    out.append((sep, text[pos:]))
    return [(s, p.strip()) for s, p in out if p.strip()]


def _sep_kind(sep: str) -> str:
    s = sep.strip()
    if not s:
        return ""
    if s[0] in ",;":
        return ","
    if s in "-–—":
        return "-"
    return "and"


def split_authors(text: str) -> list[str]:
    """Split a list of author names ("Glazer - Alstone", "Akst, Lewis & Young").

    Hyphens without spaces separate names only when the whole text is one word
    of three or more parts ("Fowler-Freeman-Stone"); "Seidler-Winkler" and
    "Jean-Pierre Rampal" stay intact."""
    text = text.strip()
    if text and not re.search(r"\s", text) and text.count("-") >= 2:
        return [p for p in text.split("-") if p]
    return [p for _, p in _split_list(text)]


# ------------------------------------------------------------ 245 $c authors

_WORK_MARK = re.compile(r"(?:^|(?<=[\s,;]))[a-z]\)\s*")
_WORDS = r"text|texte|worte|words|lyrics|paroles"
_MUSIC = r"musik|music|musique"
_BOTH = re.compile(
    rf"(?i)\b(?P<w1>{_WORDS})\s+(?:und|u\.|&|and|et)\s+(?P<m1>{_MUSIC})\b"
    rf"|\b(?P<m2>{_MUSIC})\s+(?:und|u\.|&|and|et)\s+(?P<w2>{_WORDS})\b")
_BY = r"\s*(?::|\s(?:von|by|de|di|du)\b|\s(?=d'))\s*"
_AUTHOR_ROLES = (
    (re.compile(rf"(?i)({_MUSIC}|musica|composed|komponiert){_BY}"), "composer"),
    (re.compile(rf"(?i)({_WORDS}|parole|versi|libretto|dichtung){_BY}"), "lyricist"),
    (re.compile(r"(?i)(arr\.|arranged|arrangement|bearb\.|bearbeitet|bearbeitung|fa-burden|faux-bourdon"
                rf"|harmoni[sz]ed|orchestrated|instrumentiert|adapt\.|adapted){_BY}"), "arranger"),
)
_ADAPTED_FROM = re.compile(r"(?i)(adapt\.|adapted)\s+from\s+(.+?)\s+by\s+(.+)")
_LEADING_BY = re.compile(r"(?i)(?:von|v\.|by)\s+")
_AUTHOR_TITLES = re.compile(r"^(?:(?:Dr|Prof|Professor)\.?\s+)+")


def _clean_author(name: str) -> str:
    name = re.sub(r"\[([^\]]*)\]", r"\1", name)
    name = _AUTHOR_TITLES.sub("", name.strip())
    return re.sub(r"\s+", " ", name).strip(" ,;:")


def parse_responsibility(text: str) -> list[PersonCredit]:
    """Authors from one 245 $c. Role prefixes ("Musik:", "paroles de") give
    composer/lyricist/arranger; without one the credit is an `author`."""
    work = _WORK_MARK.sub(", ", text.strip())
    both: list[tuple[str, str]] = []

    def protect(m: re.Match) -> str:
        both.append((m.group("m1") or m.group("m2"), m.group("w1") or m.group("w2")))
        return f"\x01{len(both) - 1}\x01"

    work = _BOTH.sub(protect, work)
    credits: list[PersonCredit] = []

    def add(name: str, roles: list[tuple[str | None, str]]) -> None:
        name = _clean_author(re.sub(r"\x01(\d+)\x01", lambda m: " und ".join(both[int(m.group(1))]), name))
        for word, category in roles:
            if re.search(r"[^\W\d_]", name):
                credits.append(PersonCredit(name, role=word, role_category=category,
                                            role_term=None if category == "author" else category,
                                            source_text=text))

    sticky: list[tuple[str | None, str]] | None = None
    for sep, piece in _split_list(work):
        if sep.strip().casefold() not in _AND_WORDS:
            sticky = None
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
        add(piece, roles or [(None, "author")])
    return credits


# ---------------------------------------------------------- 500 $a role words

def _instr(core: str) -> str:
    return rf"(?:am |an der |at the |au |al |à )?(?:{core})(?:-?(?:begleitung|begl\.|solo))?"


_LEXICON_SPEC = (
    # Titles and filler: consumed in front of a name, no role.
    (r"dr\.|prof\.|proff\.|professor|cav\.|comm\.|kgl\.|königl\.|k\. ?k\.|studienrat|herr|frau|fräulein"
     r"|frl\.|melle\.|mlle\.?|mme\.|madame|monsieur|mr\.|mrs\.|miss|sir|sig\.|sig\.ra|signor|signora"
     r"|lieut\.|m\.o|maestro|orchesterbegl\.|orchester-?begleitung", None, None),
    (r"dir\.?|dirig\.?|dirigent(?:in)?|dirigiert von|dirigé par|direction|sous la direction de"
     r"|under the direction of|cond\.?|cond\. by|conducted by|conductor|leitung|unter leitung(?: von)?"
     r"|unter leit\.?(?: (?:seines|ihres|des) \w+)?|(?:hof|ober)?kapellm(?:eister|str)?\.?"
     r"|(?:general)?musikdirektor|chef d'orchestre|diretta da|diretto da|direttore|onder leiding van"
     r"|o\.l\.v\.|chormeister|chorleiter", "conductor", "conductor"),
    (r"mezzo-?sopran(?:o|istin)?", "vocal", "mezzo-soprano"),
    (r"sopran(?:o|istin)?|sopr\.?|soprani", "vocal", "soprano"),
    (r"(?:counter|kontra)tenor", "vocal", "countertenor"),
    (r"tenor(?:e|ist)?|ténor|ten\.", "vocal", "tenor"),
    (r"bass-?bariton(?:e)?", "vocal", "bass-baritone"),
    (r"bariton(?:e|o)?|baryton|bartion|bar\.", "vocal", "baritone"),
    (r"alt(?:istin)?|alto|contralto|cont\.?", "vocal", "contralto"),
    (r"bass|baß|basso|basse", "vocal", "bass"),
    (r"gesang|gesungen von(?: der| dem)?|gesungen vom|ges\.|sung by|vocal|vocals|vocalist(?:in)?"
     r"|(?:with )?vocal (?:chorus|refrain)(?: by)?|refrain|refraingesang|chanté par|chantée par"
     r"|chanteuse(?: légère)?|chanteur|cantato da|gezongen door|(?:gesangs)?duett|duet"
     r"|(?:kammer|opern|hofopern|konzert)?sänger(?:in)?|(?:ober)?kantor|cantor", "vocal", "voice"),
    (_instr(r"flügelhorn|zither|mandoline?|glockenspiel|celesta|cembalo|harmonium|okarina|ocarina"
            r"|mundharmonika|harmonica|vibraphon(?:e)?|tuba|fagott|bassoon"), "instrumental", None),
    (_instr(r"\w*flügel|piano(?:forte)?|klavier|hammerklavier|pianist(?:in)?"), "instrumental", "piano"),
    (_instr(r"(?:violon)?cello|cellist(?:in)?"), "instrumental", "cello"),
    (_instr(r"violine?|geige|violon|violino|violinist(?:in)?"), "instrumental", "violin"),
    (_instr(r"viola|bratsche"), "instrumental", "viola"),
    (_instr(r"kontrabass|kontrabaß|double-bass|contrabass"), "instrumental", "double-bass"),
    (_instr(r"(?:tenor-|alt-|bariton-|sopran-)?saxophon(?:e)?|sax"), "instrumental", "saxophone"),
    (_instr(r"klarinette|clarinet(?:te)?|clarinetto"), "instrumental", "clarinet"),
    (_instr(r"flöte|flute|flûte|flauto"), "instrumental", "flute"),
    (_instr(r"oboe|hautbois"), "instrumental", "oboe"),
    (_instr(r"trompete|trumpet|tromp\.|trompette|tromba|kornett|cornet"), "instrumental", "trumpet"),
    (_instr(r"posaune|trombone"), "instrumental", "trombone"),
    (_instr(r"horn|waldhorn"), "instrumental", "horn"),
    (_instr(r"harfe|harp|harpe|arpa"), "instrumental", "harp"),
    (_instr(r"orgel|organ|orgue|organo"), "instrumental", "organ"),
    (_instr(r"gitarre|guitar|guitare|chitarra"), "instrumental", "guitar"),
    (_instr(r"banjo"), "instrumental", "banjo"),
    (_instr(r"akkordeon|accordion|accordéon|ziehharmonika|handharmonika"), "instrumental", "accordion"),
    (_instr(r"bandoneon"), "instrumental", "bandoneon"),
    (_instr(r"xylophon(?:e)?"), "instrumental", "xylophone"),
    (_instr(r"schlagzeug|drums"), "instrumental", "drums"),
    (_instr(r"percussion"), "instrumental", "percussion"),
    (r"begleitung|accompanied by|begleiter(?:in)?", "accompanist", None),
    (r"gespielt von(?: der| dem)?|gespielt vom|played by|joué par|eseguito da", "ensemble", None),
)
_LEXICON = [(re.compile(p), c, t) for p, c, t in _LEXICON_SPEC]
# Ensemble labels that only count with a colon ("orchestre: membres de ..."), never "Orchester Fred Hermann".
_COLON_ENSEMBLE = re.compile(r"orchestre|orchester|orchestra|chor|chœur")


def _lookup(key: str, colon: bool) -> tuple[str | None, str | None] | None:
    """(category, term) of a role word or title; category None for a title."""
    for pattern, category, term in _LEXICON:
        if pattern.fullmatch(key):
            return category, term
    if colon and _COLON_ENSEMBLE.fullmatch(key):
        return "ensemble", None
    return None


def _take_role(text: str) -> tuple[_Role | None, str, bool, bool]:
    """Consume leading role words and titles: (role, rest, had colon, unknown label)."""
    tokens = text.split()
    role, i, colon_seen = None, 0, False
    while i < len(tokens):
        for n in (4, 3, 2, 1):
            if i + n > len(tokens):
                continue
            phrase = " ".join(tokens[i:i + n])
            colon = phrase.endswith(":")
            hit = _lookup(phrase.rstrip(":").casefold(), colon)
            if hit:
                if hit[0] and role is None:
                    role = _Role(phrase.rstrip(":"), hit[0], hit[1])
                colon_seen |= colon
                i += n
                break
        else:
            break
    rest = tokens[i:]
    unknown = any(t.endswith(":") for t in rest[:3])
    return role, " ".join(rest), colon_seen, unknown


# ----------------------------------------------------------- 500 $a vocabulary

_ATTR = {
    "ital", "ital.", "italian", "italienisch", "italiano", "italien", "deutsch", "german", "englisch",
    "english", "french", "français", "francais", "französisch", "in", "i.", "en", "auf", "im", "sung",
    "original", "key", "tonart", "whistling", "pfeifen", "kunstpfeifen", "solo", "accomp.",
    "accompaniment", "accompagnement", "d'orchestre", "mixte", "and", "und", "&", "et", "u.", "with",
    "mit", "w.", "m.", "av.", "avec", "by", "of", "a", "an",
}
_GENERIC = {
    "großes", "grosses", "großem", "grossem", "großer", "grosser", "große", "grosse", "großen", "kleines",
    "kleinem", "kleiner", "gemischter", "gemischtes", "mixed", "full", "salon", "streich", "string", "tanz",
    "dance", "sinfonie", "symphonie", "symphony", "symphonic", "opern", "männer", "frauen", "damen",
    "kinder", "knaben", "kirchen", "bauern", "schrammel", "jazz", "blas", "militär", "kammer", "haus", "kur",
    "unterhaltungs", "jodler", "ballroom", "accordion", "vocal", "refrain", "the", "das", "der", "die",
    "des", "dem", "den", "ein", "eine", "einem", "les", "aus", "membres", "members", "mitgl.",
    "mitglieder", "original", "tiroler", "wiener", "bayrische", "bayerische", "bayrischer", "schweizer",
    "steirische", "steirisches",
}
_PARTICLES = {"van", "von", "de", "dal", "di", "da", "du", "del", "della", "dei", "des", "la", "le", "ter",
              "ten", "zu", "y", "jr.", "jun.", "sen.", "d'"}
_POSSESSIVE = {"s.", "sein", "seine", "seinem", "seinen", "seiner", "his", "her", "their", "ihr", "ihre",
               "ihrem", "ihren", "son", "sa", "ses", "leur"}
_ENSEMBLE_WORDS = {
    "orchester", "orchestra", "orchestre", "orch.", "orch", "band", "kapelle", "chor", "chœur", "choeur",
    "chœurs", "choeurs", "choir", "chorus", "coro", "ensemble", "quartett", "quartet", "quintett",
    "quintet", "sextett", "sextet", "terzett", "trio", "singers", "regiment", "regt.", "regt", "schrammeln",
    "gesellschaft", "groupe", "solisten", "soloists", "players",
}
_ENSEMBLE_SUFFIXES = ("orchester", "kapelle", "chor", "quartett", "quintett", "sextett", "terzett", "musik",
                      "schrammeln", "band")
_AFFILIATION = {"oper", "opéra", "opera", "staatsoper", "stadttheater", "hofoper", "hoftheater", "theater",
                "théâtre", "theatre", "scala", "comique", "metropolitan", "volksoper", "staatstheater",
                "landestheater"}
_AFFILIATION_LINKS = {"von", "vom", "der", "des", "dem", "de", "du", "la", "le", "of", "the", "at", "am",
                      "an", "im", "zu", "della", "del", "di"}
_ARTICLES = {"die", "the", "les", "der", "das", "la", "le", "il", "de", "los", "las"}
_LEADING_ARTICLE = re.compile(r"^(?:the|das|die|der|den|dem|les|la|le|il)\s+")

_ABBREVIATIONS = {
    "sopr", "ten", "bar", "dir", "dirig", "cond", "kapellm", "kapellmstr", "kgl", "königl", "prof", "proff",
    "dr", "lieut", "mlle", "melle", "mme", "mr", "mrs", "st", "cav", "comm", "sig", "orch", "ital", "ges",
    "berl", "philharm", "mitgl", "gren", "regt", "ad", "jr", "jun", "sen", "accomp", "begl", "orchesterbegl",
    "ca", "nr", "op", "no", "vgl", "av", "leit", "adapt", "tromp", "arr", "bearb", "frl", "hr", "geb",
}

NOT_PERFORMER = re.compile(
    r"(?i)\b(aufgenommen|aufnahme|laut\b|vgl\b|siehe|matrize|etikett|reproduktion|digitalisat|katalog)")
YEAR = re.compile(r"(?<!\d)\d{4}(?!\d)")
# "Hammerklavier aus dem Jahre 1790": a year describing an instrument, not the recording.
_OBJECT_YEAR = re.compile(r"(?i)\s*\b(?:aus dem|vom) jahre?\s+\d{4}")
_PLACEHOLDER = re.compile(r"\x00(\d+)\x00")


def _bare(token: str) -> str:
    return re.sub(r"^[ld]'", "", token.strip(",;:\"'()").casefold())


def _is_abbreviation(word: str) -> bool:
    w = word.lstrip("(\"'")
    if not w or "\x00" in w:
        return False
    if "." in w or (len(w) == 1 and w.isalpha()) or (w.isdigit() and len(w) <= 2):
        return True
    return w.casefold() in _ABBREVIATIONS


def _sentences(text: str) -> list[str]:
    """Split at sentence ends, keeping abbreviations ("Sopr.", "Dir.", "W.") intact."""
    out, start = [], 0
    for m in re.finditer(r"\.\s+", text):
        before = text[start:m.start()].split()
        nxt = text[m.end():m.end() + 1]
        if not before or _is_abbreviation(before[-1]) or nxt.islower():
            continue
        out.append(text[start:m.start()])
        start = m.end()
    out.append(text[start:])
    last = out[-1].rstrip()
    if last.endswith(".") and not _is_abbreviation(last.split()[-1][:-1]):
        out[-1] = last[:-1]
    return [s.strip() for s in out if s.strip()]


def _is_ensemble_token(token: str) -> bool:
    for part in _bare(token).split("-"):
        if part in _ENSEMBLE_WORDS:
            return True
        if any(part.endswith(s) and len(part) >= len(s) + 4 for s in _ENSEMBLE_SUFFIXES):
            return True
    return False


def _ensemble_count(text: str) -> int:
    return sum(_is_ensemble_token(t) for t in _PLACEHOLDER.sub(" ", text).split())


def _is_role_word(word: str) -> bool:
    hit = _lookup(word, False)
    return bool(hit and hit[0])


def _generic_part(part: str) -> bool:
    return (part in _GENERIC or part in _ATTR or part in _ENSEMBLE_WORDS or part in _PARTICLES
            or _is_role_word(part))


def _named_ensemble(text: str) -> bool:
    """True if the ensemble phrase carries a name ("Odeon-Orchester"), False for a
    generic one ("Großes Sinfonie-Orchester", "his Band") or a description."""
    if re.search(r'"[^"]+"', text):
        return True
    named = False
    for token in text.split():
        bare = _bare(token)
        if bare in _POSSESSIVE:
            return False
        shown = re.sub(r"^[ldLD]'", "", token.strip(",;:\"'()"))
        for part in (p for p in bare.split("-") if p):
            if _generic_part(part):
                continue
            stem = next((part[:-len(s)] for s in _ENSEMBLE_SUFFIXES
                         if part.endswith(s) and len(part) >= len(s) + 4), None)
            if stem is not None:
                named |= stem not in _GENERIC
                continue
            if shown[:1].isupper():
                named = True
            else:
                return False  # a lowercase description: "Englands greatest strict tempo band"
    return named


def _possessive(text: str) -> bool:
    """"seinem Jazz-Symphonikern", "s. Solisten": the person's own band, unnamed."""
    return bool(text) and _bare(text.split()[0]) in _POSSESSIVE


def _generic_ensemble_only(text: str) -> bool:
    tokens = text.split()
    return bool(tokens) and (text.endswith("-") or (
        any(_is_ensemble_token(t) for t in tokens)
        and all(all(_generic_part(p) for p in _bare(t).split("-") if p) for t in tokens)))


def _token_kind(token: str) -> str:
    bare = _bare(token)
    if not bare or bare in _ATTR or bare in _GENERIC:
        return "attr"
    if bare.endswith(("begleitung", "begl.", "solo")):
        return "attr"
    if _is_role_word(bare):
        return "role"
    if bare in _PARTICLES:
        return "particle"
    if re.search(r"\d", bare):
        return "other"
    return "name" if token.lstrip("\"'(")[:1].isupper() else "other"


def _cut_affiliation(tokens: list[str]) -> list[str]:
    """Drop "von der Großen Oper St. Petersburg", "de l'Opéra-Comique", "Staatsoper Berlin"."""
    for i, token in enumerate(tokens):
        if any(p in _AFFILIATION for p in _bare(token).split("-")):
            k = i
            if k >= 2 and tokens[k - 1].casefold() not in _AFFILIATION_LINKS \
                    and tokens[k - 2].casefold() in _AFFILIATION_LINKS:
                k -= 1  # one adjective: "der Großen Oper"
            while k > 0 and tokens[k - 1].casefold() in _AFFILIATION_LINKS:
                k -= 1
            return tokens[:k]
    return tokens


# ------------------------------------------------------------ 500 $a parser

_WITH = r"(?i:mit|with|avec)|con|met|w\.|m\.|av\."
_ROLE_AHEAD = (r"(?i:sous la direction de|under the direction of|conducted by|cond\.|unter leit(?:ung|\.)"
               r"|dirigiert von|diretta da|diretto da|onder leiding van)\s"
               r"|(?:Dir|Dirig|Dirigent|Leitung|Direction|Cond)\.?:")
_SUBSPLIT = re.compile(
    rf"(?:^|\s+)(?P<with>{_WITH})\s+|\s+(?=(?:{_ROLE_AHEAD}))|\s+dirigiert\s+(?!von\b)")


def _subpieces(kind: str, piece: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    for m in _SUBSPLIT.finditer(piece):
        out.append((kind, piece[pos:m.start()]))
        kind = "with" if m.group("with") else "and"
        pos = m.end()
    out.append((kind, piece[pos:]))
    return [(k, p.strip()) for k, p in out if p.strip() or k == "with"]


class _Unreadable(Exception):
    pass


class _Segment:
    """Parse state for one sentence of a note."""

    def __init__(self, text: str, parens: list[str], note_ensembles: int):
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
        pieces = _split_list(self.text)
        merged: list[tuple[str, str]] = []
        for sep, piece in pieces:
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
        if kind == "with":
            self.mode, self.sticky = "with", None
        paren_ids = [int(i) for i in _PLACEHOLDER.findall(raw)]
        core = _LEADING_ARTICLE.sub("", _PLACEHOLDER.sub(" ", raw).strip())
        core = re.sub(r"\s+", " ", core).strip()
        if not core:
            for i in paren_ids:
                self.paren(i, None)
            return
        role, rest, colon, unknown = _take_role(core)
        if unknown:
            raise _Unreadable
        if role and role.category == "ensemble" or _ensemble_count(rest) or _possessive(rest):
            self.ensemble(rest, paren_ids)
            return
        tokens = _cut_affiliation(rest.split())
        if rest and not tokens:
            if role:
                self.role_only(kind, role, colon, rest="")
            return  # affiliation such as "Staatsoper Berlin"
        kinds = [_token_kind(t) for t in tokens]
        if "name" not in kinds:
            if role:
                self.role_only(kind, role, colon, rest=" ".join(tokens))
            for i in paren_ids:
                self.paren(i, None)
            return
        if not role and kind == "," and self.last == "ensemble" and len(tokens) <= 2:
            self.credits[-1].name_as_credited += ", " + self.restore(raw)  # "Odeon-Orchester, Berlin"
            return
        if "other" in kinds:
            raise _Unreadable
        if tokens[0] == "M." and len(tokens) == 2:
            tokens = tokens[1:]  # "M. Lestelly": Monsieur
        name = " ".join(tokens).strip(" ,;:")
        if not role and len(tokens) == 1 and (
                self.mode == "with" or (kind == "," and self.last in ("person", "generic"))):
            return  # a place or affiliation after a name: "Alfred Jerger, Staatsoper, Wien"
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

    def role_only(self, kind: str, role: _Role, colon: bool, rest: str) -> None:
        if role.category == "ensemble":
            return
        if colon and not rest:
            self.sticky = role  # "Gesang:" before the names
        elif self.pending and kind in (",", "-", "paren"):
            self.apply(role, self.pending)  # "Beniamino Gigli, tenor"
            self.pending, self.last = [], "person"

    def ensemble(self, rest: str, paren_ids: list[int]) -> None:
        self.pending, self.sticky = [], None
        if rest and _named_ensemble(rest):
            name = rest
            with_parens = []
            for i in paren_ids:
                content = self.parens[i].strip()
                if YEAR.search(content):
                    continue
                if re.match(r"(?i)(?:with|mit|avec)\s", content):
                    with_parens.append(i)
                else:
                    name += f" ({content})"  # "The Radio Philharmonic Orchestra (Hilversum)"
            self.add(name, None, "ensemble")
            self.last = "ensemble"
        else:
            self.last = "generic"
            with_parens = [i for i in paren_ids if re.match(r"(?i)(?:with|mit|avec)\s", self.parens[i].strip())]
        for i in with_parens:
            self.paren(i, None)

    def paren(self, index: int, credit: PersonCredit | None) -> None:
        content = self.parens[index].strip()
        if YEAR.search(content):
            return  # "(1876-1949)", "(b. 1888)"
        m = re.match(r"(?i)(?:with|mit|avec)\s+", content)
        if m:
            self.piece("with", content[m.end():])  # "(with vocal chorus by Jack Payne)"
            return
        role, rest, _, _ = _take_role(content)
        if role and not rest and role.category != "ensemble":
            if credit:
                self.apply(role, [credit])  # "Gré Brouwenstijn (sopr.)"
                self.pending = [c for c in self.pending if c is not credit]
            else:
                self.role_only("paren", role, False, "")


def parse_note(text: str) -> list[PersonCredit]:
    """Performers from one 500 $a note. Notes about the recording itself (dates,
    sources) are dropped per sentence; attributes (language, accompaniment,
    voice without a name) give no credit."""
    work = re.sub(r"\s*\[\.\.\.\]", "", text.strip())
    work = re.sub(r"\[([^\]]*)\]", r"\1", work)
    work = re.sub(r"(?<!\S)u\.(?=\S)", "u. ", work)
    work = _OBJECT_YEAR.sub("", work)
    parens: list[str] = []

    def protect(m: re.Match) -> str:
        parens.append(m.group(1))
        return f"\x00{len(parens) - 1}\x00"

    work = re.sub(r"\(([^()]*)\)", protect, work)
    note_ensembles = _ensemble_count(work)
    credits: list[PersonCredit] = []
    for sentence in _sentences(work):
        plain = _PLACEHOLDER.sub(" ", sentence)
        if NOT_PERFORMER.search(plain) or YEAR.search(plain):
            continue
        segment = _Segment(sentence, parens, note_ensembles)
        try:
            credits += segment.parse()
        except _Unreadable:
            if re.search(r"[^\W\d_]", sentence):
                credits.append(PersonCredit(segment.restore(sentence), role_category="performer"))
    if any(c.role_category == "instrumental" for c in credits):
        for c in credits:  # "Baß:" in a list of instruments is the double bass
            if c.role_term == "bass" and c.role and c.role.casefold() in ("bass", "baß"):
                c.role_category, c.role_term = "instrumental", "double-bass"
    for c in credits:
        c.source_text = text
    return credits

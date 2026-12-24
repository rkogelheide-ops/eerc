"""Read title, persons, registration and claimant from one raw CCE entry.

Entry shapes (see the design): "Title; [form,] words and music by A and B [of U. S.]. [place,
publisher.] © June 4, 1929; 2 c. June 5; E pub. 6530; Claimant, place." Before 1909:
"…, by A. [n] Claimant, place. C 161932, Sept. 14, 1907." In 1946: "SURNAME, GIVEN, 1922-
Title; words by …. © 12-18-46; claimant; EU56952." Renewals: "Title; w & m A. © 23Apr19;
E6532. R12788; 9Nov46; claimant (A), place."
"""

import re

from catalogue.cce.model import Entry, Person, surname_key
from catalogue.cce.segment import RawEntry

# role phrases, longest first; value = role
_ROLE_PHRASES = [
    (r"words and music(?: by)?", "words_and_music"), (r"words and melody(?: by)?", "words_and_music"),
    (r"w(?:ords)? ?(?:and|&) ?m(?:elody|usic)?\.?(?: by)?", "words_and_music"),
    (r"lyrics? and music(?: by)?", "words_and_music"), (r"written and composed by", "words_and_music"),
    (r"text und musik von", "words_and_music"), (r"paroles et musique(?: de| par)?", "words_and_music"),
    (r"harmonized and arr\. by", "arranger"), (r"arranged by", "arranger"), (r"arr[.,](?: by| von)?", "arranger"),
    (r"orch\. by", "arranger"), (r"transcribed(?: by)?", "arranger"), (r"setting(?: by)?", "arranger"),
    (r"(?:English )?(?:tr\.|translated|translation)(?: by)?", "translator"),
    (r"text v(?:on|\.)", "words"), (r"ged(?:icht|\.) von", "words"),
    (r"(?:English )?(?:words|lyrics?|text|poem)(?: by)?", "words"),
    (r"paroles(?: de)?", "words"), (r"po[ée]sie(?: de)?", "words"), (r"versi(?: di)?", "words"),
    (r"parole(?: di)?", "words"), (r"testo di", "words"),
    (r"music(?: by)?", "music"), (r"melod(?:y|ies)(?: by)?", "music"), (r"musik von", "music"),
    (r"musica(?: di)?", "music"), (r"musique(?: de| par)?", "music"), (r"composed by", "music"),
    (r"w", "words"), (r"m", "music"),
    (r"by", "music"),
    (r"(?<=, )von", "words_and_music"), (r"(?<=, )di", "music"), (r"(?<=, )de", "music"),
]
_ROLE = re.compile(r"(?:(?<=[\s,;:(])|^)(" + "|".join(p for p, _ in _ROLE_PHRASES) + r")(?=\s|$)", re.I)
_ROLE_OF = [(re.compile(rf"^(?:{p.replace('(?<=, )', '')})$", re.I), r) for p, r in _ROLE_PHRASES]

_COUNTRY = re.compile(
    r"\[?\s*(?:both |all )?(?<!pseud\. )of ((?:U\. ?S[.\w]{0,3}(?: A\.)?)|(?:[A-Z][a-z]+(?: [A-Z][a-z]+)?))\]?")
_NAME_END = re.compile(
    r";|©|\[(?!i\. ?e\.|pseud)|\(| 4to\b| pf\.| orch\.| (?:with|for|in) [a-z]| [a-z]{4,}\b(?! [A-Z]\.)| \d")
_JUNK = re.compile(r"[|@©_]")
# abbreviated given names and titles: "Benj. Hapgood Burt" goes on after the dot, "Stanley. Washington" not
_ABBREV = frozenset("geo benj chas thos jas jos jno wm wmn saml richd fredk edw theo chr alex hy mrs mme mlle "
                    "messrs dr prof rev capt col sgt lieut hon mons wilh ferd frz".split())
_PARTICLES = frozenset("von van vom zu de der den des di da du del della la le ten ter y e jr sr".split())
_NOT_NAMES = frozenset("jan feb mar apr may june jun july jul aug sept sep oct nov dec op no nos vol pf orch "
                       "pts".split())
_SPLIT_NAMES = re.compile(r"\s+(?:and|und|et|e|&)\s+|,\s+(?!jr\b|sr\b|Jr\b|Sr\b)")
_PSEUD = re.compile(r"\[i\. ?e\.\s*([^\]]+)\]|\[pseud\. of ([^\]]+)\]", re.I)

_MONTHS = {m: i for i, ms in enumerate(
    [("jan",), ("feb",), ("mar",), ("apr",), ("may",), ("jun", "june"), ("jul", "july"), ("aug",),
     ("sep", "sept"), ("oct",), ("nov",), ("dec",)], 1) for m in ms}
_DATE_WORDS = re.compile(r"\b(Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)\.?\s+(\d{1,2})\s*[.,]?\s*(\d{4})?")
_DATE_NUM = re.compile(r"\b(\d{1,2})-\s?(\d{1,2})-\s?(\d{2})\b")
_DATE_SHORT = re.compile(r"\b(\d{1,2})(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)(\d{2})\b")
_REG = re.compile(r"\b(E (?:pub|unp|for)\.|E[PUF]|C|E)\s?(\d{3,7})\b")
_CAPS_NAME = re.compile(
    r"^([A-Z][A-Z'’\-]+(?: [A-Z][A-Z'’\-]+)*), ([A-Z][A-Z.'’\-]*(?: [A-Z][A-Z.'’\-]*)*)(?:, \d{4}-(?:\d{4})?)?[.]?\s+(?=\S)")
_INVERTED = re.compile(r"^(.+?) \((The|A|An|La|Le|Les|L'|Der|Die|Das|El|Il|Lo|Un|Une|Ein|Eine)\)(?=\s|$|[;,:])", re.I)
_PARENT = re.compile(
    r"\b(?:from|aus|in|(?<!sie )(?<!que )(?<!les )(?<!xte )de|from the)\s+(?:(?:the|der|dem|die|das|des|la|le|l')\s+)?(?:[a-z\-]+,?\s+){0,3}?"
    r"([A-Z][^;©]*?)(?=,\s|\s+by\s|;|\.\s|\s+\d|$)")


def _date(text: str, year: int) -> str | None:
    m = _DATE_WORDS.search(text)
    if m:
        month = _MONTHS[m.group(1).lower()[:3] if m.group(1).lower()[:4] != "sept" else "sep"]
        day = int(m.group(2))
        y = int(m.group(3)) if m.group(3) else year
        y = year if y > year + 1 else y                       # OCR "1986" for 1936 in a 1936 volume
        return f"{y:04d}-{month:02d}-{day:02d}" if 1 <= day <= 31 and 1890 <= y <= 1950 else None
    m = _DATE_NUM.search(text)
    if m:
        month, day, y = int(m.group(1)), int(m.group(2)), 1900 + int(m.group(3))
        return f"{y:04d}-{month:02d}-{day:02d}" if 1 <= month <= 12 and 1 <= day <= 31 else None
    m = _DATE_SHORT.search(text)
    if m:
        return f"{1900 + int(m.group(3)):04d}-{_MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    return None


def _sentence_case(title: str) -> str:
    letters = [c for c in title if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.7:
        title = title.lower()
        return title[:1].upper() + title[1:]
    return title


def _title(head: str) -> str:
    head = head.strip(" .,;:")
    m = _INVERTED.match(head)
    if m:
        rest = head[m.end():]
        article = m.group(2)
        word = m.group(1)
        head = f"{article} {word[:1].lower()}{word[1:]}{rest}" if not word.isupper() else f"{article} {word}{rest}"
    return _sentence_case(head).strip()


def _role(phrase: str) -> str:
    for pattern, role in _ROLE_OF:
        if pattern.match(phrase):
            return role
    return "music"


def _names(text: str) -> tuple[list[str], str | None, list[tuple[str, str]]]:
    """Names in a role's text, the country after them, and pseudonym pairs."""
    country = None
    m = _COUNTRY.search(text)
    if m:
        country = m.group(1)
        text = text[:m.start()]
    end = _NAME_END.search(text)
    if end:
        text = text[:end.start()]
    junk = _JUNK.search(text)
    if junk:
        text = text[:junk.start()]
    text = _cut_sentence(text)
    pairs = []
    names = []
    for part in _SPLIT_NAMES.split(text.strip(" .,;:")):
        part = re.sub(r"^(?:(?:and|&)\s*)?(?:arr\.\s*)?", "", part.strip(" .,;:'’‘\"")).strip(" .,;:'’‘\"")
        if not part or not re.search(r"[A-Z]", part):
            continue
        p = _PSEUD.search(part)
        if p:
            real = (p.group(1) or p.group(2)).strip(" .")
            printed = re.sub(r"\s+", " ", _PSEUD.sub(" ", part)).strip()
            if p.group(1) and real and printed and all(w.endswith(".") for w in real.split()):
                real = f"{real} {printed.split()[-1]}"          # "Anne [i. e. A. P.] Jones"
            pairs.append((printed, real))
            part = printed
        part = _clean_name(part)
        if part is None:
            continue
        if part.endswith(("jr", "sr", "Jr", "Sr")):
            part += "."
        names.append(part)
    return names, country, pairs


def _cut_sentence(text: str) -> str:
    """The text up to a full stop after a whole word: "Jack Stanley. Washington, …" -> "Jack Stanley"."""
    for m in re.finditer(r"([^\W\d_][\w'’\-]*)\.\s+(?=[A-Z])", text):
        word = m.group(1)
        before = _SPLIT_NAMES.split(text[:m.start(1)])[-1]
        if len(word) >= 3 and word.lower() not in _ABBREV and not word.isupper() and (
                len(word) > 4 or re.search(r"\w", before)):             # "Rob. Bodanzky" goes on
            return text[:m.end(1)]
    return text


def _clean_name(part: str) -> str | None:
    """The name without trailing OCR debris, or None when it is no person's name."""
    tokens = part.split()
    for i, token in enumerate(tokens):
        if re.search(r"\d", token) or (token[:1].islower() and token.strip(".,").lower() not in _PARTICLES):
            tokens = tokens[:i]
            break
    name = " ".join(tokens).strip(" .,;:")
    if not name or name.lower() in _NOT_NAMES or _PUBLISHER.search(name):
        return None
    if not any(len(re.sub(r"[^\w]", "", t)) >= 2 and not t.endswith(".") for t in name.split()):
        return None                                           # "J. B.", "A": initials only
    return name


def _persons(text: str) -> tuple[list[Person], list[tuple[str, str]], list[str]]:
    """Persons with role, pseudonym pairs, and the roles named without a person ("w and melody.")."""
    persons: list[Person] = []
    pairs: list[tuple[str, str]] = []
    nameless: list[str] = []
    text = re.sub(r"\[((?:words|music|lyrics?|words and music)(?: by)?|by)\]", r"\1", text)   # "[words by] A"
    text = re.sub(r"\bwords\s*\.\.\.\s*by\b", "words and music by", text, flags=re.I)        # 1946 "Words ... by"
    marks = list(_ROLE.finditer(text))
    bare = _FORM_THEN_NAME.match(text[:marks[0].start()] if marks else text)
    stop = re.search(r";|,?\s*\[?of [A-Z]", bare.group(1)) if bare else None
    if bare and (stop or marks):                              # "waltz, Arnoldo Sartorio, of Germany ;"
        seg = bare.group(1)
        names, country, found = _names(seg[:stop.start()] if stop else seg)
        if not country and stop:
            country = (_COUNTRY.match(seg[stop.start():].lstrip(" ,")) or [None, None])[1]
        pairs += found
        persons += [Person(n, "music", country) for n in names if len(n.split()) >= 2]
    for k, m in enumerate(marks):
        stop = marks[k + 1].start() if k + 1 < len(marks) else len(text)
        following = text[m.end():stop].lstrip(" ,.:")
        if re.match(r"[a-z]+\b", following) and following.split()[0].strip(".,").lower() not in _PARTICLES:
            continue                                          # "Hatch music co.": no role
        names, country, found = _names(text[m.end():stop])
        if not names:
            if m.group(1).lower() not in ("by", "w", "m"):
                nameless.append(_role(m.group(1)))
            continue
        pairs += found
        role = _role(m.group(1))
        persons += [Person(n, role, country) for n in names]
        if country:
            for p in persons:
                p.country = p.country or country
    return persons, pairs, nameless


_PUBLISHER = re.compile(r"\b(?:co|inc|corp|corporation|ltd|pub|publishing|publisher|music|press|company|bros|"
                        r"sons|edition|editions|verlag|studios?|productions?|records?)\b\.?", re.I)
_HEADING_INLINE = re.compile(r"^([A-Z][\w'’\-]+(?: [A-Z][\w'’\-]+)?) \(([^)]*[A-Za-z][^)]*)\)\s+(?=\S)")
_ARTICLES = frozenset("the a an la le les l' der die das el il lo un une ein eine".split())
_FORM_THEN_NAME = re.compile(r"^\s*[a-z][a-z’'\- ]{1,40}?,\s+([A-Z].*)$", re.S)
_STRONG_ROLE = re.compile(r"\s(?:(?:words|lyrics?) and (?:music|melody)|words|lyrics?|music) by\b|"
                          r"\s(?:paroles|musique) de\b", re.I)
_TITLE_JUNK = re.compile(r"^(?:[|_~:;.,\s\-—]+|CATALOG OF\s+|no\. \d+, \d{4}\s+)+")
_FORM_LINE = re.compile(r"^(?:\d{1,4}\s+(?=[A-Z]{2}))?(?:For [^.;©]{3,80}\.\s+)+(?:[A-Z][A-Z'’\-]{2,}\.\s+)?")
_KEY_MARK = re.compile(r"[;,]\s*E\s?[PUF]\s?-?\s?[0-9%]{3,7}\s*[.,:]")
_DASHES = re.compile(r"—+|-{3,}")


def _own_part(text: str, heading: str | None) -> tuple[str, str | None]:
    """A 1946 entry's own text and heading: OCR can leave earlier entries of the page in front of it."""
    cuts = sorted({m.end() for m in _KEY_MARK.finditer(text)} | {m.start() for m in _DASHES.finditer(text)})
    cuts = [c for c in cuts if len(text) - c > 15]
    if not cuts:
        return text, heading
    start = cuts[-1]
    for c in [0] + cuts[:-1]:                                 # the last composer heading before the entry
        caps = _CAPS_NAME.match(text[c:].lstrip(" .,:;|—-"))
        if caps:
            heading = caps.group(0).strip()
    own = text[start:].lstrip(" .,:;|")
    if own.startswith(("—", "-")):                            # "—— Title": same composer as before
        return own.lstrip("—- "), heading
    return own, None if start > 0 else heading


def _heading_person(heading: str) -> str:
    """'THOMPSON, CATHERINE RUTH, 1911-' -> 'Catherine Ruth Thompson'."""
    sur, _, given = heading.partition(",")
    given = re.sub(r",?\s*\d{4}-.*$", "", given).strip(" ,")
    given = given[:-1] if given.endswith(".") and not re.search(r"\b\w\.$", given) else given
    return f"{given.title() if given.isupper() else given} {sur.strip().title()}".strip()


def _bad_title(title: str) -> bool:
    """A fragment from a wrong entry boundary: "1910", "orch. 4to.", "York, lung, Bethel"."""
    return not re.search(r"[^\W\d_]{2}", title) or "©" in title or title[:1].islower()


def _claimant_people(claimant: str | None) -> list[str]:
    """The persons who claim an unpublished work (they are its authors), publishers excluded."""
    if not claimant:
        return []
    head = claimant.split(", ")[0]
    if _PUBLISHER.search(head):
        return []
    names = [n.strip(" .") for n in re.split(r"\s+(?:and|&)\s+", head)]
    return [n for n in names if len(n.split()) >= 2 and re.match(r"^[A-Z]", n)]


def _split_title(text: str) -> tuple[str, str]:
    """(title part, rest): the title ends at the first ";", at a ":" before a role phrase, at a credit
    ("… words and music by …") or at the "©"."""
    semi = text.find(";")
    colon = re.search(r":\s+(?=(?:w|m|words|music|by)\b)", text)
    if colon and (semi < 0 or colon.start() < semi):
        return text[:colon.start()], text[colon.end():]
    strong = _STRONG_ROLE.search(text)
    copy = text.find("©")
    ends = [(semi, 1)] + ([(strong.start(), 0)] if strong else []) + [(copy, 0)]
    ends = [(at, skip) for at, skip in ends if at >= 0]
    if ends:
        at, skip = min(ends)
        return text[:at], text[at + skip:]
    role = _ROLE.search(text)
    if role and role.start() > 0:
        return text[:role.start()], text[role.start():]
    return text, ""


def parse_entry(raw: RawEntry, year: int, previous_title: str | None) -> Entry | None:
    """The entry's fields, or None when no title or no registration can be read."""
    text = raw.text.strip()
    persons: list[Person] = []
    head_person = None
    heading = raw.heading
    text = re.sub(r"^(?:no\. \d+, \d{4}\s+)+", "", text)          # issue header "no. 7, 1926" before a title
    keyed = bool(raw.reg_key and not raw.reg_key.startswith("R"))
    if keyed:
        text, heading = _own_part(text, heading)
        text = _FORM_LINE.sub("", text)
    caps = _CAPS_NAME.match(text)
    if caps and keyed:
        head_person = f"{caps.group(2).strip().title()} {caps.group(1).title()}"
        text = text[caps.end():]
    elif heading and keyed and "," in heading:
        head_person = _heading_person(heading)
    if keyed:
        text = _FORM_LINE.sub("", text)
    if raw.heading and text[:1].islower() and not raw.reg_key:
        text = f"{raw.heading} {text}"
    inline = _HEADING_INLINE.match(text) if not raw.reg_key else None
    if inline and inline.group(2).strip().lower() not in _ARTICLES:   # "Thompson (Roy) Ballad", not "Nite (The)"
        head_person = f"{_given_name(inline.group(2))} {inline.group(1)}"
        text = text[inline.end():]

    if raw.repeat_title:
        title, rest = previous_title or "", text
    else:
        title_part, rest = _split_title(text)
        title = _title(_TITLE_JUNK.sub("", title_part))
        if title and _bad_title(title):
            return None
    if not title or len(title) > 200:
        return None
    body = rest[:rest.find("©")] if "©" in rest else rest
    parent = None
    pm = _PARENT.search(body)
    if pm:
        parent = pm.group(1).strip(" .,")
        body = body[:pm.start()] + body[pm.end():]          # "von" in "Der graf von Luxemburg" is no role
    found, pairs, nameless = _persons(body)
    if head_person:
        same = [p for p in found if surname_key(p.name) and surname_key(p.name) == surname_key(head_person)]
        for p in same:                                        # "DICKMAN, MAX" heading, "words … by M. Dickman"
            p.full_name = head_person
        if not same:
            persons.append(Person(head_person, "music", None))
    persons += found

    tail = text[text.find("©"):] if "©" in text else rest
    reg = _REG.search(tail)
    if raw.reg_key and not raw.reg_key.startswith("R"):
        reg_class, reg_number = raw.reg_key[:2], raw.reg_key[2:]
    elif reg:
        reg_class, reg_number = reg.group(1), reg.group(2)
    else:
        reg_class = reg_number = None
    reg_date = _date(tail, year)
    if reg_number is None and reg_date is None:
        return None
    claimant = None
    if reg and not raw.reg_key:
        after = tail[reg.end():].strip(" ;.,")
        if after:
            claimant = re.sub(r"\s*\d{1,6}$", "", after).strip(" ;.,") or None
    if reg_class in ("E unp.", "EU") and not any(p.role in ("music", "words", "words_and_music") for p in persons):
        role = next((r for r in nameless if r in ("music", "words", "words_and_music")), "music")
        persons = [Person(n, role, None) for n in _claimant_people(claimant)] + persons
    ident =raw.reg_key if raw.reg_key else str(raw.numbers[0])
    return Entry(f"{raw.volume}#{ident}", raw.volume, year, raw.numbers, title, parent, persons, reg_class,
                 reg_number, reg_date, claimant, pairs, raw.text, renewal=bool(raw.reg_key and raw.reg_key.startswith("R")))


def _given_name(text: str) -> str:
    """'Roy' -> 'Roy'; 'H..E.' -> 'H. E.'"""
    text = re.sub(r"\.{2,}", ".", text.strip())
    return re.sub(r"\s+", " ", re.sub(r"\.(?=[A-Z])", ". ", text)).strip()

"""Read title, persons, registration and claimant from one raw CCE entry.

Entry shapes (see the design): "Title; [form,] words and music by A and B [of U. S.]. [place,
publisher.] © June 4, 1929; 2 c. June 5; E pub. 6530; Claimant, place." Before 1909:
"…, by A. [n] Claimant, place. C 161932, Sept. 14, 1907." In 1946: "SURNAME, GIVEN, 1922-
Title; words by …. © 12-18-46; claimant; EU56952." Renewals: "Title; w & m A. © 23Apr19;
E6532. R12788; 9Nov46; claimant (A), place."
"""

import re

from catalogue.cce.model import Entry, Person
from catalogue.cce.segment import RawEntry

# role phrases, longest first; value = role
_ROLE_PHRASES = [
    (r"words and music(?: by)?", "words_and_music"), (r"words and melody(?: by)?", "words_and_music"),
    (r"w(?:ords)? ?(?:and|&) ?m(?:elody|usic)?\.?(?: by)?", "words_and_music"),
    (r"lyrics? and music(?: by)?", "words_and_music"), (r"written and composed by", "words_and_music"),
    (r"text und musik von", "words_and_music"), (r"paroles et musique de", "words_and_music"),
    (r"harmonized and arr\. by", "arranger"), (r"arranged by", "arranger"), (r"arr\.(?: by| von)?", "arranger"),
    (r"orch\. by", "arranger"),
    (r"(?:English )?(?:tr\.|translated|translation)(?: by)?", "translator"),
    (r"text von", "words"), (r"(?:English )?(?:words|lyrics?|text|poem)(?: by)?", "words"),
    (r"paroles de", "words"), (r"versi di", "words"), (r"testo di", "words"),
    (r"music(?: by)?", "music"), (r"melody(?: by)?", "music"), (r"musik von", "music"),
    (r"musica di", "music"), (r"musique de", "music"), (r"composed by", "music"),
    (r"w", "words"), (r"m", "music"),
    (r"by", "music"),
    (r"(?<=, )von", "words_and_music"), (r"(?<=, )di", "music"), (r"(?<=, )de", "music"),
]
_ROLE = re.compile(r"(?:(?<=[\s,;:(])|^)(" + "|".join(p for p, _ in _ROLE_PHRASES) + r")(?=\s|$)", re.I)
_ROLE_OF = [(re.compile(rf"^(?:{p.replace('(?<=, )', '')})$", re.I), r) for p, r in _ROLE_PHRASES]

_COUNTRY = re.compile(r"\[?\s*(?:both |all )?of ((?:U\. ?S\.(?: A\.)?)|(?:[A-Z][a-z]+(?: [A-Z][a-z]+)?))\]?")
_NAME_END = re.compile(
    r";|©|\[(?!i\. ?e\.)|\(| 4to\b| pf\.| orch\.| (?:with|for|in) [a-z]| [a-z]{4,}\b(?! [A-Z]\.)| \d")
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
    r"\b(?:from|aus|in|de|from the)\s+(?:(?:the|der|dem|die|das|des|la|le|l')\s+)?(?:[a-z\-]+,?\s+){0,3}?"
    r"([A-Z][^;©]*?)(?=,\s|\s+by\s|;|\.\s|\s+\d|$)")


def _date(text: str, year: int) -> str | None:
    m = _DATE_WORDS.search(text)
    if m:
        month = _MONTHS[m.group(1).lower()[:3] if m.group(1).lower()[:4] != "sept" else "sep"]
        day = int(m.group(2))
        y = int(m.group(3)) if m.group(3) else year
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
    pairs = []
    names = []
    for part in _SPLIT_NAMES.split(text.strip(" .,;:")):
        part = part.strip(" .,;:")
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
        if part.endswith(("jr", "sr", "Jr", "Sr")):
            part += "."
        names.append(part)
    return names, country, pairs


def _persons(text: str) -> tuple[list[Person], list[tuple[str, str]], list[str]]:
    """Persons with role, pseudonym pairs, and the roles named without a person ("w and melody.")."""
    persons: list[Person] = []
    pairs: list[tuple[str, str]] = []
    nameless: list[str] = []
    marks = list(_ROLE.finditer(text))
    for k, m in enumerate(marks):
        stop = marks[k + 1].start() if k + 1 < len(marks) else len(text)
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
    """(title part, rest): the title ends at the first ";" or at a ":" before a role phrase."""
    semi = text.find(";")
    colon = re.search(r":\s+(?=(?:w|m|words|music|by)\b)", text)
    if colon and (semi < 0 or colon.start() < semi):
        return text[:colon.start()], text[colon.end():]
    if semi >= 0:
        return text[:semi], text[semi + 1:]
    role = _ROLE.search(text)
    if role and role.start() > 0:
        return text[:role.start()], text[role.start():]
    return text, ""


def parse_entry(raw: RawEntry, year: int, previous_title: str | None) -> Entry | None:
    """The entry's fields, or None when no title or no registration can be read."""
    text = raw.text.strip()
    persons: list[Person] = []
    head_person = None
    caps = _CAPS_NAME.match(text)
    if caps and raw.reg_key and not raw.reg_key.startswith("R"):
        head_person = f"{caps.group(2).strip().title()} {caps.group(1).title()}"
        text = text[caps.end():]
    elif raw.heading and raw.reg_key and "," in raw.heading:
        sur, given = raw.heading.split(",", 1)
        head_person = f"{re.sub(r',? \\d{4}-.*$', '', given).strip()} {sur.title()}"
    if raw.heading and text[:1].islower() and not raw.reg_key:
        text = f"{raw.heading} {text}"
    inline = _HEADING_INLINE.match(text) if not raw.reg_key else None
    if inline and inline.group(2).strip().lower() not in _ARTICLES:   # "Thompson (Roy) Ballad", not "Nite (The)"
        head_person = f"{_given_name(inline.group(2))} {inline.group(1)}"
        text = text[inline.end():]

    reg_at = text.find("©")
    if raw.repeat_title:
        title, rest = previous_title or "", text
    else:
        title_part, rest = _split_title(text if reg_at < 0 else text[:reg_at] + text[reg_at:])
        title = _title(title_part)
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
    if reg_class in ("E unp.", "EU") and not persons:
        role = nameless[0] if nameless else "music"
        persons = [Person(n, role, None) for n in _claimant_people(claimant)]
    ident =raw.reg_key if raw.reg_key else str(raw.numbers[0])
    return Entry(f"{raw.volume}#{ident}", raw.volume, year, raw.numbers, title, parent, persons, reg_class,
                 reg_number, reg_date, claimant, pairs, raw.text, renewal=bool(raw.reg_key and raw.reg_key.startswith("R")))


def _given_name(text: str) -> str:
    """'Roy' -> 'Roy'; 'H..E.' -> 'H. E.'"""
    text = re.sub(r"\.{2,}", ".", text.strip())
    return re.sub(r"\s+", " ", re.sub(r"\.(?=[A-Z])", ". ", text)).strip()

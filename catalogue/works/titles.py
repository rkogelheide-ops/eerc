"""Parse a side title, as the source writes it, into segments that may name a work.

Conventions handled (coarse v1, refined from samples later):

- " / " separates the sides of a disc in BnF and Discogs titles (Discogs falls back to the
  release title when the side is unknown); in SLUB it starts the statement of
  responsibility, which is dropped; DNB catalogues one side per record.
- "Work : Part", "Part : aus \"Work\"", "Title : fox trot", "Fantasie : aus \"Traviata\"".
- "Part (Translation)", "Part = Translation".
- Catalogue numbers (op., KV, BWV, D, Hob.) and recording-part markers ("II. Teil",
  "Part 2", "1. Fortsetzung"), which describe the side, not the work.
"""

import re

from catalogue.works.model import TitleSegment

FORMS = ("fantasie", "potpourri", "selection", "fox trot", "fox-trot", "foxtrot", "slowfox", "slow fox",
         "marsch", "march", "marche", "walzer", "waltz", "valse", "tango", "polka", "rumba", "one-step",
         "one step", "lied", "volkslied", "schlager", "couplet", "chanson", "duett", "arie", "aria",
         "romanze")
_FORM = "|".join(re.escape(f) for f in FORMS)
_FORM_ONLY = re.compile(rf"^(?:{_FORM})$", re.I)
# "aus \"Tosca\"", "from \"Show\"", "aus der Operette: \"X\"", optionally after a form word.
_FROM = re.compile(rf"^(?:(?P<form>{_FORM})\s+)?(?:(?:aus|from|de|du|di|dalla|dal)\b|a\.\s*d\.)(?P<rest>.*)$", re.I)
_QUOTED = re.compile(r"[\"“„«»]\s*([^\"“”„«»]+?)\s*[\"“”«»]")
_PART = re.compile(r"[,:;]?\s*\b((?:[IVX]+|\d+)\.\s*Teil|Part\s+\d+|\d+\.\s*Fortsetzung|parte\s+\d+)\b", re.I)
_CATNO = re.compile(r"[,;]?\s*\b((?:[Oo]p\.?\s*\d+(?:,?\s*(?:no|nr|n°)\.?\s*\d+)?)|KV\.?\s*\d+|K\.?\s*\d{2,3}|BWV\s*\d+|D\s*\d+|Hob\.\s*[IVX]+:\d+)\b")
_FULLY_QUOTED = re.compile(r"^[\"“„«]\s*([^\"“”„«»]+?)\s*[\"“”«»]$")
# Sources that write a subtitle after " : " (MARC 245 $b) rather than "Work : Part".
SUBTITLE_SOURCES = frozenset({"dnb", "slub"})
_TRAILING_BRACKET = re.compile(r"^(?P<head>.+?)\s*\((?P<inner>[^()]+)\)\s*$")
# '"Eine kleine Nachtmusik". Serenade, G-Dur, ...': a quoted title, then a description of it.
_LEADING_QUOTED = re.compile(r"^[\"“„«]\s*([^\"“”„«»]+?)\s*[\"“”«»]\s*[.,]\s+\S")
# 'aus Rigoletto"': the opening quote is missing, the closing one is there.
_UNOPENED = re.compile(r"^\s*([^\"“”„«»]+?)\s*[\"“”«»]\s*$")


# All double quote marks count as one family, so '„X"' is a pair (#290).
_DOUBLE_QUOTES = "\"„“”‟«»"
_INCH = re.compile(r'(?<=\d)"')    # 10", 12": an inch sign, not a quotation mark


def _clean(s: str) -> str:
    """Trim a segment, keeping its quotation marks balanced (#290).

    A pair that encloses the whole text is dropped. With an odd number of marks, the mark at
    the start (else at the end) lost its partner where the title was cut, and is dropped; a
    '"' after a digit is an inch sign: it is not counted and stays. Other marks stay as the source wrote them.
    """
    s = s.strip().strip(" ,;:.").strip()
    if not s.strip(_DOUBLE_QUOTES + " "):
        return ""
    m = _FULLY_QUOTED.match(s)
    if m:
        return m.group(1).strip(" ,;:.").strip()
    inner = s[1:-1]
    if len(s) > 2 and s[0] in _DOUBLE_QUOTES and s[-1] in _DOUBLE_QUOTES and not any(q in inner for q in _DOUBLE_QUOTES):
        return inner.strip(" ,;:.").strip()    # '»X«' and other fully quoted forms
    if sum(_INCH.sub("", s).count(q) for q in _DOUBLE_QUOTES) % 2:
        if s[:1] in _DOUBLE_QUOTES:
            s = s[1:]
        elif s[-1:] in _DOUBLE_QUOTES and not _INCH.search(s[-2:]):
            s = s[:-1]
    return s.strip().strip(" ,;:.").strip()


def parse_title(title: str | None, source: str) -> list[TitleSegment]:
    """Segments of one side title; [] for an empty title. source is source.code."""
    if not title or not title.strip():
        return []
    title = title.strip()
    if source == "slub":
        title = title.split(" / ", 1)[0]
        parts = [title]
    elif source in ("bnf", "discogs", "sbn"):
        parts = [p for p in title.split(" / ") if p.strip()]
    else:
        parts = [title]
    many = len(parts) > 1
    segments = [_segment(p, i if many else None, source) for i, p in enumerate(parts)]
    return [s for s in segments if s is not None]


def _from_clause(text: str) -> tuple[str | None, str | None] | None:
    """(form, parent) of an "aus \"X\"" clause, parent None if nothing is quoted; None if no clause."""
    m = _FROM.match(text.strip())
    if not m:
        return None
    quoted = _QUOTED.search(m.group("rest")) or _UNOPENED.match(m.group("rest"))
    form = m.group("form").lower() if m.group("form") else None
    return form, (_clean(quoted.group(1)) if quoted else None)


def _segment(text: str, side: int | None, source: str) -> TitleSegment | None:
    recording_part = catalogue_no = form = parent = subtitle = None
    m = _PART.search(text)
    if m:
        recording_part = m.group(1)
        # "Work : II. Teil, Romanze": keep the " : " that separated the marker from the work
        keep = " : " if m.group(0).lstrip().startswith(":") and text[m.end():].strip(" ,;") else ""
        text = text[:m.start()] + keep + text[m.end():].lstrip(" ,;")
    m = _CATNO.search(text)
    if m:
        catalogue_no = m.group(1)
        text = text[:m.start()] + text[m.end():]
    text = text.strip(" ,;:")

    if " : " in text:
        head, tail = (s.strip() for s in text.split(" : ", 1))
        clause = _from_clause(tail)
        if clause is not None:
            form, parent = clause
            if _FORM_ONLY.match(head):
                form = head.lower()
                head = ""
            text = head
        elif _FORM_ONLY.match(tail):
            form, text = tail.lower(), head
        elif _FORM_ONLY.match(head):
            form, text = head.lower(), tail
        elif _FULLY_QUOTED.match(tail):          # 'È il sol dell'anima : "Rigoletto"'
            parent, text = _FULLY_QUOTED.match(tail).group(1), head
        elif source in SUBTITLE_SOURCES:         # subtitle: often a translation, kept as one
            subtitle, text = tail, head
        else:
            parent, text = head, tail
    else:
        clause = _from_clause(text)
        if clause is not None and clause[1]:      # "Fantasie aus \"Traviata\""
            form, parent = clause
            text = ""

    m = _LEADING_QUOTED.match(text)
    if m:
        text = m.group(1)

    translations: tuple[str, ...] = ()
    if " = " in text:
        first, *rest = text.split(" = ")
        text, translations = first, tuple(_clean(r) for r in rest if _clean(r))
    else:
        m = _TRAILING_BRACKET.match(text)
        if m and _clean(m.group("inner")):
            text, translations = m.group("head"), (_clean(m.group("inner")),)
    subtitle = _clean(subtitle) if subtitle else None
    if subtitle:
        translations += (subtitle,)

    text = _clean(text)
    parent = _clean(parent) if parent else None
    if not text:                                  # only form + parent: the parent is the work
        text, parent = parent or "", None
    if not text:
        return None
    return TitleSegment(side, text, parent or None, translations, catalogue_no, form, recording_part, subtitle or None)

"""Raw source values cleaned the same way by importers, work matching and the website.

- Invisible characters: the sources carry characters that show as nothing but split words
  when titles are compared ("Ai͏̈da" against the authority work "Aida", #170).
- Placeholder titles: cataloguing notes such as "[Titre ?]" or "Unknown Title" are no
  titles; an entry with one has no title (#169). The raw value stays in the source record.
- Vague dates: a date that allows more than three calendar years ("19xx", "[193.]",
  "1900-1959") says about as much as no date and counts as none (owner, #221).
"""

import re

# Removed from stored and shown text: they carry no meaning in the sources' titles.
INVISIBLE = "͏​­﻿"    # combining grapheme joiner, zero-width space, soft hyphen, BOM
# Ignored when titles are compared, but kept in the text: the zero-width (non-)joiner
# shapes Indic and Arabic script.
JOINERS = "‌‍"

_INVISIBLE = re.compile(f"[{INVISIBLE}]")
_MATCH_INVISIBLE = re.compile(f"[{INVISIBLE}{JOINERS}]")


def strip_invisible(text: str) -> str:
    """The text without invisible characters (joiners kept)."""
    return _INVISIBLE.sub("", text)


def strip_for_matching(text: str) -> str:
    """The text without any invisible character, joiners included: for comparing titles."""
    return _MATCH_INVISIBLE.sub("", text)


_PLACEHOLDER = (
    r"titre\s*\?|titre\s+[àa]\s+tr[\w]*|sans\s+titre|ohne\s+titel|keine\s+angaben|ohne\s+angaben"
    r"|nicht\s+lesbar|keine\s+transliteration\s+m[öo]glich|\.\.\.|…|\?"
)
# One placeholder, bracketed or not, possibly repeated for both sides ("[…] / […]");
# or "Unknown Title" / "Untitled" with at most a part number after it ("Unknown Title - Part 2").
_PLACEHOLDER_TITLE = re.compile(
    rf"\s*(?:\[?\s*(?:{_PLACEHOLDER})\s*\]?)(?:\s*/\s*\[?\s*(?:{_PLACEHOLDER})\s*\]?)*\s*\.?\s*"
    r"|\s*(?:unknown\s+title|untitled)\s*(?:[-–]\s*(?:part\s+)?\d+|[(（][^()（）]*[)）])?\s*\.?\s*",
    re.IGNORECASE)


def is_placeholder_title(title: str | None) -> bool:
    """Whether the title is a cataloguing placeholder, not a title."""
    return bool(title) and _PLACEHOLDER_TITLE.fullmatch(title) is not None


def clean_title(title: str | None) -> str | None:
    """The title without invisible characters; None for a placeholder or an empty title."""
    if title is None:
        return None
    title = strip_invisible(title)
    if not title.strip() or is_placeholder_title(title):
        return None
    return title


# year_to - year_from of the widest date that still names a year: three calendar years.
MAX_YEAR_SPAN = 2


def precise_years(year_from: int | None, year_to: int | None) -> bool:
    """Whether the date names a year: it has one and allows at most three calendar years."""
    if year_from is None:
        return False
    return (year_to if year_to is not None else year_from) - year_from <= MAX_YEAR_SPAN

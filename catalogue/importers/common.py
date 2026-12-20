"""Helpers shared by the importers: year ranges, JSON lines, MARC fields."""

import json
import re
import unicodedata
from collections.abc import Iterator
from pathlib import Path

from catalogue.clean import precise_years

FIRST, LAST = 1880, 1979   # years outside the shellac era are not dates here

RANGE = re.compile(r"(?<!\d)(1[89]\d\d)\s*[-–/]\s*(1[89]\d\d)(?!\d)")
YEAR = re.compile(r"(?<!\d)(1[89]\d\d)(?!\d)")
# "19291009": year, month and day written together
COMPACT_DATE = re.compile(r"(?<!\d)(1[89]\d\d)(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d)")
# "[19]50": the cataloguer supplied the century
SUPPLIED_CENTURY = re.compile(r"(?<!\d)\[(1[89])\](\d\d)(?!\d)")


def _in_era(year: int) -> bool:
    return FIRST <= year <= LAST


def parse_year_range(text: str | None) -> tuple[int | None, int | None]:
    """Earliest and latest possible year of a date as written ('1902-09?', '1906-1908', '[19]50').

    A date that allows more than three calendar years ('192-', '19xx', '1900-1959') gives no
    year (owner, #221); the date text stays as the source writes it.
    """
    if not text:
        return None, None
    m = RANGE.search(text)
    if m and _in_era(int(m.group(1))) and _in_era(int(m.group(2))):
        start, end = int(m.group(1)), int(m.group(2))
        return (start, end) if precise_years(start, end) else (None, None)
    for pattern in (YEAR, COMPACT_DATE):
        for m in pattern.finditer(text):
            if _in_era(int(m.group(1))):
                return int(m.group(1)), int(m.group(1))
    m = SUPPLIED_CENTURY.search(text)
    if m and _in_era(year := int(m.group(1) + m.group(2))):
        return year, year
    return None, None


def read_jsonl(path: Path) -> Iterator[dict]:
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def marc_fields(record: dict, tag: str, ind1: str | None = None) -> list[list]:
    """Data fields [tag, ind1, ind2, [[code, value], ...]] with this tag (and ind1)."""
    return [f for f in record.get("df", []) if f[0] == tag and (ind1 is None or f[1] == ind1)]


def subfields(field: list, code: str) -> list[str]:
    """Values of one subfield code, NFC-normalised (sources mix composed and decomposed forms)."""
    return [unicodedata.normalize("NFC", value) for c, value in field[3] if c == code and value is not None]

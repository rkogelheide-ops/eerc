"""Helpers shared by the importers: year ranges, JSON lines, MARC fields."""

import json
import re
import unicodedata
from collections.abc import Iterator
from pathlib import Path

FIRST, LAST = 1880, 1979   # years outside the shellac era are not dates here

RANGE = re.compile(r"(?<!\d)(1[89]\d\d)\s*[-–/]\s*(1[89]\d\d)(?!\d)")
YEAR = re.compile(r"(?<!\d)(1[89]\d\d)(?!\d)")
DECADE = re.compile(r"(?<!\d)(1[89]\d)(?:[-xu.?])(?!\d)")
CENTURY = re.compile(r"(?<!\d)(1[89])(?:xx|uu|\.\.)", re.IGNORECASE)


def _in_era(year: int) -> bool:
    return FIRST <= year <= LAST


def parse_year_range(text: str | None) -> tuple[int | None, int | None]:
    """Earliest and latest possible year of a date as written ('1902-09?', '192-', '19xx')."""
    if not text:
        return None, None
    m = RANGE.search(text)
    if m and _in_era(int(m.group(1))) and _in_era(int(m.group(2))):
        return int(m.group(1)), int(m.group(2))
    for m in YEAR.finditer(text):
        if _in_era(int(m.group(1))):
            return int(m.group(1)), int(m.group(1))
    m = DECADE.search(text)
    if m:
        start = int(m.group(1)) * 10
        return start, start + 9
    m = CENTURY.search(text)
    if m:
        start = int(m.group(1)) * 100
        return start, start + 99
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

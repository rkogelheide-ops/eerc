"""Which CCE volumes the MVP reads: New Series Part 3 music, July 1906 – 1946."""

import csv
import re
from dataclasses import dataclass
from pathlib import Path

FIRST_YEAR, LAST_YEAR = 1906, 1946
_YEAR = re.compile(r"\b(1[89]\d\d)\b")


@dataclass(frozen=True)
class Volume:
    """One OCR file. kind: entries | renewals | title_index.

    layout: 'auto' (numbered entries, bracket or end layout chosen by the segmenter),
    'mid' (1906: bare number after the header),
    'heading' (1946 published/unpublished: composer headings, keyed by registration number),
    'renewals' (1946 renewals, keyed by renewal number).
    """
    identifier: str
    title: str
    year: int
    kind: str
    file: str
    layout: str


def select(tsv: Path) -> list[Volume]:
    """The volumes of volumes.tsv in scope, sorted by year and identifier."""
    found = []
    with open(tsv, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            title = row["title"]
            if "Supplemental Index" in title or "Third Series" in title:
                continue
            if "Musical Compositions" not in title and "Music" not in title:
                continue
            year = _YEAR.search(title)
            if not year or not FIRST_YEAR <= int(year.group(1)) <= LAST_YEAR:
                continue
            year = int(year.group(1))
            if "Title Index" in title:
                kind, layout = "title_index", "auto"
            elif "Renewals" in title:
                kind, layout = "renewals", "renewals"
            else:
                kind = "entries"
                layout = {1946: "heading", 1906: "mid"}.get(year, "auto")
            found.append(Volume(row["identifier"], title, year, kind, row["djvu_txt"], layout))
    return sorted((v for v in found if v.kind != "title_index"), key=lambda v: (v.year, v.identifier))

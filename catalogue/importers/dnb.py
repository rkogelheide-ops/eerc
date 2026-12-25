"""DNB importer: MARC 21 records of the Deutsches Musikarchiv (dnb_records_full.jsonl).

Reproduction records (digitised copies) create no mention; read() attaches them
to the original they point to, which marks its copy as digitised.
"""

import re
from collections.abc import Iterator
from pathlib import Path

from catalogue.importers.common import marc_fields, parse_year_range, read_jsonl, subfields
from catalogue.importers.credit_text import parse_note, parse_responsibility
from catalogue.importers.model import CopyData, IssueData, MentionData, PersonCredit, SourceRecord

SOURCE_CODE = "dnb"
RECORD_URL = "https://d-nb.info/"
RESOLVER = "https://nbn-resolving.org/"
# Access to the digitised copies, checked 2026-11-30 on three copies without login
# (e.g. urn:nbn:de:101:1-201511058658): the DNB player answers "Der Zugriff auf
# die Publikation ist nur an den Lesesaalrechnern der Deutschen Nationalbibliothek
# möglich."
DNB_ACCESS_NOTE = "Only in the DNB reading rooms"

RECORDED_NOTE = re.compile(r"aufgenommen|aufnahme", re.IGNORECASE)
DAY = re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b")


def is_reproduction(record: dict) -> bool:
    return (record.get("leader") or "       ")[6] == "a" and bool(marc_fields(record, "776"))


def _idn(record: dict) -> str | None:
    return record.get("cf", {}).get("001")


def read(data_dir: Path) -> Iterator[SourceRecord]:
    path = Path(data_dir) / "dnb_records_full.jsonl"
    reproductions: dict[str, list[dict]] = {}
    for record in read_jsonl(path):
        if not is_reproduction(record):
            continue
        url = next((u for f in marc_fields(record, "856") for u in subfields(f, "u")
                    if u.startswith(RESOLVER)), None)
        for f in marc_fields(record, "776"):
            for w in subfields(f, "w"):
                if w.startswith("(DE-101)"):
                    entry = {"idn": _idn(record), "url": url}
                    if entry not in reproductions.setdefault(w[len("(DE-101)"):], []):
                        reproductions[w[len("(DE-101)"):]].append(entry)
    seen = set()
    for record in read_jsonl(path):
        idn = _idn(record)
        if not idn or idn in seen:
            continue
        seen.add(idn)
        if idn in reproductions:
            record = {**record, "_reproductions": reproductions[idn]}
        yield SourceRecord(idn, record)


def _title(record: dict) -> str | None:
    for f in marc_fields(record, "245"):
        parts = subfields(f, "a") + subfields(f, "n") + subfields(f, "p")
        title = ". ".join(p.strip() for p in parts if p.strip())
        for b in subfields(f, "b"):
            title = f"{title} : {b.strip()}" if title else b.strip()
        return title or None
    return None


def _date(record: dict) -> str | None:
    for tag in ("500", "518"):
        for f in marc_fields(record, tag):
            for note in subfields(f, "a"):
                if RECORDED_NOTE.search(note):
                    m = DAY.search(note)
                    if m:
                        return m.group(0)
    year = (record.get("cf", {}).get("008") or "")[7:11]
    return year if any(c.isdigit() for c in year) else None


def _persons(record: dict) -> list[PersonCredit]:
    """Authors from 245 $c and performers from 500 $a, parsed into names and roles."""
    credits = [p for f in marc_fields(record, "245") for c in subfields(f, "c") if c.strip()
               for p in parse_responsibility(c.strip())]
    credits += [p for f in marc_fields(record, "500") for note in subfields(f, "a") if note.strip()
                for p in parse_note(note.strip())]
    return credits


def record_title(payload: dict) -> str | None:
    """The record's title; every mention carries it too."""
    return _title(payload)


def issues(payload: dict) -> list[IssueData]:
    """Every 028 ind1=3 field (publisher number: $b label, $a number); none for reproductions."""
    if is_reproduction(payload):
        return []
    return [IssueData((subfields(f, "b") or [None])[0], (subfields(f, "a") or [None])[0])
            for f in marc_fields(payload, "028", ind1="3")]


def _idn_number(idn: str) -> int | None:
    """An IDN as an integer without its last character (the check digit)."""
    body = idn[:-1]
    return int(body) if body.isdigit() else None


def _side(payload: dict) -> tuple[str | None, str | None]:
    """(side, side_raw): the record with the lower IDN than its single 777 partner is A, the
    other B. No side without exactly one partner or with an IDN that does not parse."""
    partners = [w for f in marc_fields(payload, "777") for w in subfields(f, "w")]
    own = _idn(payload)
    if len(partners) != 1 or not partners[0].startswith("(DE-101)") or not own:
        return None, None
    own_n, other_n = _idn_number(own), _idn_number(partners[0][len("(DE-101)"):])
    if own_n is None or other_n is None or own_n == other_n:
        return None, None
    return ("A" if own_n < other_n else "B"), "777"


def derive(payload: dict) -> list[MentionData]:
    if is_reproduction(payload):
        return []
    idn = _idn(payload)
    issue = next(iter(marc_fields(payload, "028", ind1="3")), None)
    label = (subfields(issue, "b") or [None])[0] if issue else None
    catalog_no = (subfields(issue, "a") or [None])[0] if issue else None
    values = [v for f in marc_fields(payload, "028", ind1="1") for v in subfields(f, "a")]
    date_text = _date(payload)
    year_from, year_to = parse_year_range(date_text)
    reproductions = payload.get("_reproductions") or []
    listen = next((r["url"] for r in reproductions if r.get("url")), None)
    copy = CopyData("Deutsche Nationalbibliothek, Deutsches Musikarchiv", "D-LEdm",
                    digitised=bool(reproductions), listen_url=listen,
                    access_note=DNB_ACCESS_NOTE if reproductions else None)
    persons = _persons(payload)
    side, side_raw = _side(payload)
    return [
        MentionData(
            matrix_raw=raw, label=label, catalog_no=catalog_no, title=_title(payload),
            date_text=date_text, year_from=year_from, year_to=year_to,
            catalog_url=RECORD_URL + idn, persons=list(persons), copies=[copy],
            side=side, side_raw=side_raw, side_uncertain=side is not None,
        )
        for raw in (values or [""])
    ]

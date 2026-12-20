"""BnF importer: UNIMARC records of the BnF audiovisual department (bnf_records.jsonl)."""

import re
from collections.abc import Iterator
from pathlib import Path

from catalogue.importers.common import marc_fields, parse_year_range, read_jsonl, subfields
from catalogue.importers.model import CopyData, IssueData, MentionData, PersonCredit, SourceRecord

SOURCE_CODE = "bnf"
PERSON_TAGS = ("700", "701", "702", "710", "711", "712")
DIGITISED_ITEM = "Document numérisé"
# "[1950 (DL)]", "[DL 1951]", "[1945 [D.L.]]": the year of the legal deposit (dépôt légal) of the
# copy, often a reissue, not the recording year (#65).
LEGAL_DEPOSIT = re.compile(r"(?<![^\W\d_])d\.?\s*l\.?(?![^\W\d_])", re.IGNORECASE)


def _ark(record: dict) -> str | None:
    url = record.get("cf", {}).get("003") or ""
    i = url.find("ark:/")
    return url[i:] if i >= 0 else None


def read(data_dir: Path) -> Iterator[SourceRecord]:
    for record in read_jsonl(Path(data_dir) / "bnf_records.jsonl"):
        ark = _ark(record)
        if ark:
            yield SourceRecord(ark, record)


def _first(field: list | None, code: str) -> str | None:
    values = subfields(field, code) if field else []
    return values[0] if values else None


def _date(record: dict) -> str | None:
    # The first 210 $d with a digit: an earlier $d may continue the place ("[Hayes] $d [Middlesex]", #214),
    # and "[s.d.]" in any spelling means no date. Without one, the coded date of 100.
    d = next((v for f in marc_fields(record, "210") for v in subfields(f, "d") if any(c.isdigit() for c in v)),
             None)
    if d:
        return d.strip()
    coded = next((v for f in marc_fields(record, "100") for v in subfields(f, "a")), "")[9:13]
    if len(coded) == 4 and coded[:2].isdigit():
        return coded.replace(".", "x")
    return None


def _recording_years(date_text: str | None) -> tuple[int | None, int | None]:
    """The years of the date; none for a legal-deposit date, which dates the copy, not the recording."""
    if date_text and LEGAL_DEPOSIT.search(date_text):
        return None, None
    return parse_year_range(date_text)


def _persons(record: dict) -> list[PersonCredit]:
    credits = []
    for f in record.get("df", []):
        if f[0] not in PERSON_TAGS:
            continue
        surname, forename = _first(f, "a"), _first(f, "b")
        if not surname:
            continue
        hints = [f"bnf:{v}" for v in subfields(f, "3")]
        hints += [f"isni:{v[4:].replace(' ', '')}" for v in subfields(f, "o") if v.upper().startswith("ISNI")]
        credits.append(PersonCredit(f"{surname}, {forename}" if forename else surname, _first(f, "4"), hints))
    return credits


def _copies(record: dict) -> list[CopyData]:
    gallica = next((u for f in marc_fields(record, "856") for u in subfields(f, "u")
                    if "gallica.bnf.fr" in u), None)
    copies, seen = [], set()
    for f in marc_fields(record, "930"):
        shelfmark = _first(f, "a")
        if not shelfmark or shelfmark in seen or _first(f, "c") == DIGITISED_ITEM:
            continue
        seen.add(shelfmark)
        copies.append(CopyData("Bibliothèque nationale de France", "F-Pn", shelfmark,
                               digitised=gallica is not None, listen_url=gallica))
    return copies


def record_title(payload: dict) -> str | None:
    """The record's title (all 200 $a, joined); every mention carries it too."""
    return " / ".join(v for f in marc_fields(payload, "200") for v in subfields(f, "a")) or None


def issues(payload: dict) -> list[IssueData]:
    """Every 071 ind1=0 field (issue number: $b label, $a number)."""
    return [IssueData(_first(f, "b"), _first(f, "a")) for f in marc_fields(payload, "071", ind1="0")]


def derive(payload: dict) -> list[MentionData]:
    issue = next(iter(marc_fields(payload, "071", ind1="0")), None)
    title = record_title(payload)
    date_text = _date(payload)
    year_from, year_to = _recording_years(date_text)
    url = (payload.get("cf", {}).get("003") or "").replace("http://", "https://", 1) or None
    persons, copies = _persons(payload), _copies(payload)
    matrices = [(v, _first(f, "b")) for f in marc_fields(payload, "071", ind1="1") for v in subfields(f, "a")]
    return [
        MentionData(
            matrix_raw=raw, label=label or _first(issue, "b"), catalog_no=_first(issue, "a"),
            title=title, date_text=date_text, year_from=year_from, year_to=year_to,
            catalog_url=url, persons=list(persons), copies=list(copies),
        )
        for raw, label in (matrices or [("", None)])
    ]

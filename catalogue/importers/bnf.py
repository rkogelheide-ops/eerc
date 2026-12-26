"""BnF importer: UNIMARC records of the BnF audiovisual department (bnf_records.jsonl)."""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

from catalogue.importers.common import marc_fields, parse_year_range, read_jsonl, subfields
from catalogue.importers.model import CopyData, IssueData, MentionData, PersonCredit, SourceRecord
from catalogue.roles import PERFORMING, role_category
from catalogue.works.text import fold

SOURCE_CODE = "bnf"
PERSON_TAGS = ("700", "701", "702", "710", "711", "712")
DIGITISED_ITEM = "Document numérisé"
# "[1950 (DL)]", "[DL 1951]", "[1945 [D.L.]]": the year of the legal deposit (dépôt légal) of the
# copy, often a reissue, not the recording year (#65).
LEGAL_DEPOSIT = re.compile(r"(?<![^\W\d_])d\.?\s*l\.?(?![^\W\d_])", re.IGNORECASE)
# 071 ind1=0 with such a $c numbers a side ("n °de face", "n ° de fac", "Face"), not the disc (#253).
FACE_NUMBER = re.compile(r"fac", re.IGNORECASE)
# 071 ind1=0 with such a $c does not number one more disc of the entry ("disque 2" does).
NOT_ONE_MORE_DISC = re.compile(r"fac|album|pochette|pelure", re.IGNORECASE)
MONOFACE = "215 monoface"
# A statement with such a term names a performer: "Ranolfy, chant", "[Rex Stewart ...], groupe instr." (#278).
PERFORMER_TERM = re.compile(r"(?<!\w)(?:chant|voix|voc\.|vocal|instr|dir\.|orch\.|orchestre|orchestra)(?!\w)",
                            re.IGNORECASE)
# "[Bill Coleman, trp ; Paul Vernon, saxo... et al.]": the line-up is shortened (#278).
SHORTENED = re.compile(r"\bet\.? ?al\b|\.\.\.|…", re.IGNORECASE)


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
    """The 071 ind1=0 fields ($b label, $a number), without face numbers where the entry has another number
    (#253): "1109/1110" stays, its faces 1109 and 1110 go. Face numbers that are the only numbers stay."""
    fields = _disc_numbers(payload, FACE_NUMBER) or marc_fields(payload, "071", ind1="0")
    return [IssueData(_first(f, "b"), _first(f, "a")) for f in fields]


def _disc_numbers(payload: dict, not_a_disc: re.Pattern) -> list[list]:
    """071 ind1=0 fields without a $c matching `not_a_disc`."""
    return [f for f in marc_fields(payload, "071", ind1="0")
            if not any(not_a_disc.search(c) for c in subfields(f, "c"))]


def _side_titles(payload: dict) -> list[tuple[str, str]]:
    """(title, field) per 200 $a and $c in field order, e.g. [("MINE", "200$a"), ("SLAM BLUES", "200$c")].

    The $f/$g after a title are its statement of responsibility; they are not part of the title."""
    return [(unicodedata.normalize("NFC", value), f"200${code}") for f in marc_fields(payload, "200")
            for code, value in f[3] if code in ("a", "c") and value]


def _title_statements(payload: dict) -> list[tuple[str, str]]:
    """(text, statement) per title of 200: the title with the $e/$f/$g that follow it, and its $f/$g alone."""
    out: list[tuple[list[str], list[str]]] = []
    for f in marc_fields(payload, "200"):
        for code, value in f[3]:
            if not value:
                continue
            if code in ("a", "c"):
                out.append(([value], []))
            elif code in ("e", "f", "g") and out:
                out[-1][0].append(value)
                if code != "e":
                    out[-1][1].append(value)
    return [(" ".join(text), " ; ".join(statement)) for text, statement in out]


def _side_persons(payload: dict, persons: list[PersonCredit]) -> tuple[list[PersonCredit], list[PersonCredit]]:
    """The credits of side A and of side B, for an entry with one title per side (#278).

    A name found with one title only leaves the other side, if that side has a statement of its own (a
    performer: if it names a performer of its own). Performers of both sides often stand after the last
    title only, so without such evidence a credit stays on both sides."""
    sides = _title_statements(payload)
    texts = [f" {fold(text)} " for text, _ in sides]
    # A title without Latin letters is often the other one in Arabic script; the names match the Latin text only
    if len(sides) != 2 or not all(re.search("[a-z]", fold(title)) for title, _ in _side_titles(payload)):
        return list(persons), list(persons)
    surnames = [fold(p.name_as_credited.split(",")[0]) for p in persons]
    found = [[bool(name) and f" {name} " in text for text in texts] for name in surnames]
    performing = [role_category(p.role) in PERFORMING for p in persons]
    # A performer found with both titles may be the namesake of an author there ("arr. Lasry"): no evidence
    names_performer = [any(perf and on[side] and not on[1 - side] for perf, on in zip(performing, found))
                       or bool(PERFORMER_TERM.search(sides[side][1])) for side in (0, 1)]

    def belongs(n: int, side: int) -> bool:
        if found[n][side] or not found[n][1 - side]:
            return True
        return not (names_performer[side] if performing[n] else sides[side][1])

    on_side = [[belongs(n, side) for side in (0, 1)] for n in range(len(persons))]
    # A band on both sides with a shortened line-up: a member missing from it may still play there
    if (any(SHORTENED.search(statement) for _, statement in sides)
            and any(perf and all(on) for perf, on in zip(performing, on_side))):
        on_side = [[True, True] if perf else on for perf, on in zip(performing, on_side)]
    a, b = ([p for p, on in zip(persons, on_side) if on[side]] for side in (0, 1))
    return a, b


def _physical(payload: dict) -> list[str]:
    return [v for f in marc_fields(payload, "215") for v in subfields(f, "a")]


def _disc_count(payload: dict) -> int | None:
    """Number of discs from 215 $a ("2 disques" -> 2); None when it gives none ("Disque(s)")."""
    counts = [int(m.group()) for v in _physical(payload) if (m := re.match(r"\s*\d+", v))]
    return sum(counts) if counts else None


def _monoface(payload: dict) -> bool:
    return any("monoface" in unicodedata.normalize("NFC", v).casefold()
               for f in marc_fields(payload, "215") for _, v in f[3] if v)


def _with_sides(mentions: list[MentionData], payload: dict,
                matrices: list[tuple[str, str | None]]) -> list[MentionData]:
    """One mention per side where the entry names the sides (spec #253, BnF row); else `mentions` as they are."""
    if (_disc_count(payload) or 1) > 1 or len(_disc_numbers(payload, NOT_ONE_MORE_DISC)) > 1:
        return mentions                                    # several discs
    titles = _side_titles(payload)
    if titles and titles[0][1] != "200$a":
        return mentions                                    # a $c without an $a before it: not a side title
    if len(matrices) > 2 or len(titles) > 2:
        return mentions
    if _monoface(payload):
        if len(mentions) != 1:
            return mentions
        return [replace(mentions[0], side="A", side_raw=MONOFACE)]
    if len(matrices) == 2:
        persons = [m.persons for m in mentions]
        if len(titles) == 2:
            persons = _side_persons(payload, mentions[0].persons)
        elif len(titles) == 1:
            titles = titles * 2
        return [replace(m, side=side, side_uncertain=True, side_raw="071",
                        title=titles[i][0] if titles else m.title, persons=persons[i])
                for i, (m, side) in enumerate(zip(mentions, "AB"))]
    if len(titles) == 2 and not matrices:
        base = mentions[0]
        return [replace(base, side=side, side_uncertain=True, side_raw=field, title=title,
                        persons=persons, copies=list(base.copies))
                for (title, field), side, persons in zip(titles, "AB", _side_persons(payload, base.persons))]
    if len(titles) == 1:
        return [replace(mentions[0], side="A", side_uncertain=True, side_raw=titles[0][1], title=titles[0][0])]
    return mentions                                        # two titles and one matrix, or no title


def derive(payload: dict) -> list[MentionData]:
    issue = next(iter(marc_fields(payload, "071", ind1="0")), None)
    title = record_title(payload)
    date_text = _date(payload)
    year_from, year_to = _recording_years(date_text)
    url = (payload.get("cf", {}).get("003") or "").replace("http://", "https://", 1) or None
    persons, copies = _persons(payload), _copies(payload)
    matrices = [(v, _first(f, "b")) for f in marc_fields(payload, "071", ind1="1") for v in subfields(f, "a")]
    mentions = [
        MentionData(
            matrix_raw=raw, label=label or _first(issue, "b"), catalog_no=_first(issue, "a"),
            title=title, date_text=date_text, year_from=year_from, year_to=year_to,
            catalog_url=url, persons=list(persons), copies=list(copies),
        )
        for raw, label in (matrices or [("", None)])
    ]
    return _with_sides(mentions, payload, matrices)

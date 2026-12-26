"""SBN importer: UNIMARC disc records of the Italian union catalogue (sbn_records.jsonl).

One source record per disc (leader level 0 or 1); side records are not imported on
their own, because the disc embeds its sides in 464 ($1 embedded fields: 001, 200,
70x/71x). Mentions follow the convention of the other importers: one per record and
raw matrix value (catalogue/importers/derive.py keeps one mention per raw value), so
  - two sides and zero or two 071 ind1 1 (matrix) fields: one mention per side, A/B by 464 $v
    (1 -> A, 2 -> B; unit order and side_uncertain when $v does not decide), matrix n on the
    unit whose $v is n, unless 071 $c gives the titles the other way round (#278), each with its side's
    title and persons;
  - one side: its $v gives the side (else A, uncertain);
  - no sides and exactly two disc 200 $a: two mentions A/B, uncertain;
  - otherwise (more than two sides, counts that do not fit) one mention per matrix (or one with
    an empty matrix), with the side titles joined and the persons of all sides, side None.
Label and catalogue number: 071 ind1 0 ($c label, $a number), else 210 $c. 071 ind1 1 $c
is not used as label: it sometimes holds the side title.
Design: docs/superpowers/specs/2026-12-13-sbn-import-design.md (issue #151).
"""

import csv
import re
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

from catalogue.harvest.sbn_marc import label_part
from catalogue.importers.common import marc_fields, parse_year_range, read_jsonl, subfields
from catalogue.importers.model import CopyData, IssueData, MentionData, PersonCredit, SourceRecord
from catalogue.side_pairs import SWAP, by_titles
from catalogue.sides import normalise_side

SOURCE_CODE = "sbn"
PERSON_TAGS = ("700", "701", "702", "710", "711", "712")
PUBLISHER = "650"      # relator code of the record company (712 "Brunswick Records"): not a credit
NONSORT = re.compile("[\x88\x89\x98\x9c]")
# Names of the holding libraries (899 $1) of the harvest of 2026-12-13: Wikidata items by
# ISIL (P791, "IT-<code>"), Italian label, fetched once (the ICCU library register refused
# connections); RM0200 keeps ICBSA's own spelling. A code not listed shows as "SBN library <code>"
# (BA0557: not in Wikidata). Add a new code before importing records that hold it: unchanged
# payloads are not derived again.
LIBRARIES = Path(__file__).resolve().parent.parent / "data" / "sbn_libraries.csv"
DAY_MONTH = re.compile(r"^\s*(\d{1,2})\s*/\s*(\d{1,2})\s*$")
# A date written as just "1900" is a placeholder in SBN, not a year (#281): almost all of them
# were 100 $a type f "1900-19xx" ranges, the few others mostly album sets that cannot be from
# 1900. The date text stays; "[1900]", "1900?" or a full date keep their year.
PLACEHOLDER_YEAR = "1900"


def strip_nonsort(text: str) -> str:
    """Drop the non-sorting markers SBN puts around leading articles ("\\x88The \\x89Waltz")."""
    return NONSORT.sub("", text)


def sbn_id(value: str) -> str:
    """An SBN authority ID in the form Wikidata (P396) stores: IT\\ICCU\\DDSV\\025927 -> DDSV025927."""
    value = value.strip()
    if value.startswith("IT\\ICCU\\"):
        value = value[len("IT\\ICCU\\"):]
    return value.replace("\\", "")


def _level(record: dict) -> str:
    leader = record.get("leader") or ""
    return leader[8] if len(leader) > 8 else ""


def read(data_dir: Path) -> Iterator[SourceRecord]:
    for record in read_jsonl(Path(data_dir) / "sbn_records.jsonl"):
        record_id = record.get("cf", {}).get("001")
        if record_id and _level(record) in ("0", "1"):
            yield SourceRecord(record_id, record)


def _first(field: list | None, code: str) -> str | None:
    values = subfields(field, code) if field else []
    return values[0] if values else None


def _embedded(field: list) -> list[list]:
    """The fields embedded in a 464 ($1 starts one: tag, then indicators for tags >= 010)."""
    out = []
    for code, value in field[3]:
        if code == "1":
            tag = value[:3]
            if tag < "010":
                out.append([tag, " ", " ", [["a", value[3:]]]])
            else:
                ind = (value[3:5] + "  ")[:2]
                out.append([tag, ind[0], ind[1], []])
        elif out:
            out[-1][3].append([code, value])
    return out


def _name(field: list) -> str | None:
    surname = (_first(field, "a") or "").strip()
    forename = (_first(field, "b") or "").strip().lstrip(",").strip()
    surname = strip_nonsort(surname).rstrip(",").strip()
    if not surname:
        return None
    return f"{surname}, {forename}" if forename else surname


def _credits(fields: list[list]) -> list[PersonCredit]:
    credits = []
    for f in fields:
        if f[0] not in PERSON_TAGS:
            continue
        codes = subfields(f, "4")
        role = next((c for c in codes if re.fullmatch(r"\d{3}", c)), None)
        if role == PUBLISHER:
            continue
        name = _name(f)
        if not name:
            continue
        notes = [c for c in codes if c != role]
        credits.append(PersonCredit(name, role, [f"sbn:{sbn_id(v)}" for v in subfields(f, "3")],
                                    source_text="; ".join(notes) or None))
    return credits


def _unique(credits: list[PersonCredit]) -> list[PersonCredit]:
    seen, out = set(), []
    for c in credits:
        key = (c.name_as_credited, tuple(c.authority_hints), c.role)
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def _unit_v(fields: list[list]) -> str | None:
    """464 $v of a unit (the $v of its embedded 200), as written."""
    return next((v for f in fields if f[0] == "200" for v in subfields(f, "v")), None)


def _title(fields: list[list]) -> str | None:
    values = [strip_nonsort(v).strip() for f in fields if f[0] == "200" for v in subfields(f, "a")]
    return " / ".join(v for v in values if v) or None


def record_title(payload: dict) -> str | None:
    """The disc's own title (200 $a, joined)."""
    return _title(marc_fields(payload, "200"))


def _label(field: list | None, payload: dict) -> str | None:
    """$c of an 071 ind1 0 field without trailing set numbering ("Columbia, disco 2" -> "Columbia"),
    else 210 $c (also when $c is only numbering, such as "disco 1" or "Disco 1 - lato A")."""
    label = _first(field, "c") if field else None
    label = label_part(label.strip().strip("[]").strip()) if label else None
    if not label:
        label = next((v for f in marc_fields(payload, "210") for v in subfields(f, "c")), None)
    label = label.strip().strip("[]").strip() if label else None
    return label or None


def issues(payload: dict) -> list[IssueData]:
    """Every 071 ind1 0 field ($c label, $a catalogue number)."""
    return [IssueData(_label(f, payload), _first(f, "a")) for f in marc_fields(payload, "071", ind1="0")]


def _label_and_number(payload: dict) -> tuple[str | None, str | None]:
    issue = next(iter(marc_fields(payload, "071", ind1="0")), None)
    return _label(issue, payload), _first(issue, "a") if issue else None


def _date(payload: dict) -> str | None:
    rec = next(iter(marc_fields(payload, "922")), None)
    year = (_first(rec, "p") or "").strip() if rec else ""
    if year:
        text = year
        m = DAY_MONTH.match(_first(rec, "q") or "")
        if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(1)) <= 31:
            text = f"{year}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
        s = (_first(rec, "s") or "").strip()
        return f"{text}, {s}" if s and not _is_place(s) else text    # "$s 1917-1919": a date, not a place
    d = next((v for f in marc_fields(payload, "210") for v in subfields(f, "d")), None)
    if d and d.strip().lower() not in ("[s.d.]", "s.d."):
        return d.strip()
    coded = next((v for f in marc_fields(payload, "100") for v in subfields(f, "a")), "")
    kind, date1, date2 = coded[8:9], coded[9:13], coded[13:17]
    if kind == "f" and date1.isdigit() and len(date1) == 4 and date2.isdigit() and len(date2) == 4 and date2 > date1:
        return f"{date1}-{date2}"    # type f: published sometime between date 1 and date 2 (#281)
    if len(date1) == 4 and date1[:2].isdigit():
        return date1.replace(".", "x").replace(" ", "x")
    return None


def _is_place(value: str) -> bool:
    return any(c.isalpha() for c in value)


def _place(payload: dict) -> str | None:
    """The recording place of 922 $s ("Milano", "Camden, New Jersey"), as written (#193)."""
    rec = next(iter(marc_fields(payload, "922")), None)
    s = (_first(rec, "s") or "").strip() if rec else ""
    return s if _is_place(s) else None


@lru_cache(maxsize=1)
def _library_names() -> dict[str, str]:
    with open(LIBRARIES, encoding="utf-8", newline="") as f:
        return {row["code"]: row["name"] for row in csv.DictReader(f)}


def _copies(payload: dict) -> list[CopyData]:
    copies, seen = [], set()
    for f in marc_fields(payload, "899"):
        code = _first(f, "1")
        if not code or code in seen:
            continue
        seen.add(code)
        copies.append(CopyData(_library_names().get(code, f"SBN library {code}"), None))
    return copies


def _units(payload: dict) -> list[list]:
    return [_embedded(f) for f in marc_fields(payload, "464")]


def _matrices(payload: dict) -> list[str]:
    return [v for f in marc_fields(payload, "071", ind1="1") for v in subfields(f, "a")]


def _disc_titles(payload: dict) -> list[str]:
    titles = [strip_nonsort(v).strip() for f in marc_fields(payload, "200") for v in subfields(f, "a")]
    return [t for t in titles if t]


def _letters(units: list[list]) -> tuple[list[str], bool]:
    """The side letters of two units, and whether their $v names them; else the unit order does."""
    by_v = [normalise_side(_unit_v(fields)) for fields in units]
    named = by_v in (["A", "B"], ["B", "A"])
    return (by_v if named else ["A", "B"]), named


def stated_pairing(payload: dict) -> str | None:
    """What 071 $c says about the pairing of two matrices with the titles of sides A and B (#278).

    $c is mostly the label, but some libraries write the title there ("2EA5256", "O soave fanciulla"). KEEP:
    the first matrix has the title of side A; SWAP: that of side B; None: $c names no title."""
    matrices = [(subfields(f, "c") or [""])[0] for f in marc_fields(payload, "071", ind1="1")
                for _ in subfields(f, "a")]
    units = _units(payload)
    if len(units) == 2:
        titles = {letter: _title(fields) or "" for letter, fields in zip(_letters(units)[0], units)}
        titles = [titles["A"], titles["B"]]
    else:
        titles = _disc_titles(payload) if not units else []
    if len(matrices) != 2 or len(titles) != 2:
        return None
    return by_titles((titles[0], titles[1]), ([matrices[0]], [matrices[1]]))


def derive(payload: dict) -> list[MentionData]:
    label, catalog_no = _label_and_number(payload)
    date_text = _date(payload)
    if (date_text or "").strip() == PLACEHOLDER_YEAR:
        year_from, year_to = None, None
    else:
        year_from, year_to = parse_year_range(date_text)
    place = _place(payload)
    bid ="".join((payload.get("cf", {}).get("001") or "").split("\\")[2:])
    url = f"https://id.sbn.it/bid/{bid}" if bid else None
    copies = _copies(payload)
    disc_persons = _credits(payload.get("df", []))
    sides = _units(payload)
    matrices = _matrices(payload)

    def mention(raw, title, persons, side=None, side_raw=None, uncertain=False):
        return MentionData(matrix_raw=raw, label=label, catalog_no=catalog_no, title=title,
                           date_text=date_text, year_from=year_from, year_to=year_to, catalog_url=url,
                           side=side, side_uncertain=uncertain, side_raw=side_raw, persons=list(persons),
                           copies=list(copies), recording_place=place)

    def unit_persons(fields):
        return _unique(_credits(fields)) or disc_persons

    def matrix_by_side():
        """Matrix n goes to side n, the other way round where 071 $c says so (#278)."""
        first, second = matrices or ("", "")
        return {"A": second, "B": first} if stated_pairing(payload) == SWAP else {"A": first, "B": second}

    v_raw = [_unit_v(fields) for fields in sides]

    if len(sides) == 2 and len(matrices) in (0, 2):
        # One mention per side. 464 $v names the side; without a usable 1/2 pair the unit order does.
        letters, named = _letters(sides)
        by_side = matrix_by_side()
        out = []
        for n, (fields, letter) in enumerate(zip(sides, letters)):
            out.append(mention(by_side[letter], _title(fields), unit_persons(fields), letter, v_raw[n], not named))
        return out
    if len(sides) == 1 and len(matrices) <= 1:
        side = normalise_side(v_raw[0])
        return [mention(matrices[0] if matrices else "", _title(sides[0]), unit_persons(sides[0]),
                        side or "A", v_raw[0], side is None)]
    if sides and len(sides) == len(matrices):
        return [mention(raw, _title(fields), unit_persons(fields), None, v)
                for raw, fields, v in zip(matrices, sides, v_raw)]
    if sides:
        title = " / ".join(t for t in (_title(fields) for fields in sides) if t) or record_title(payload)
        persons = _unique([c for fields in sides for c in _credits(fields)]) or disc_persons
    else:
        titles = _disc_titles(payload)
        if len(titles) == 2 and len(matrices) in (0, 2):
            # No units: the two titles of the disc are taken as side A and B, in order
            by_side = matrix_by_side()
            return [mention(by_side[side], title, disc_persons, side, "200$a", True)
                    for side, title in zip("AB", titles)]
        title, persons = record_title(payload), disc_persons
    return [mention(raw, title, persons) for raw in (matrices or [""])]

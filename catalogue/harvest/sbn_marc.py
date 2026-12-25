"""SBN UNIMARC records: ISO 2709 parsing, the selection rule and small accessors.

No network. Records come out in the raw form the BnF harvest uses
({"leader", "cf", "df"}), so catalogue.importers.common.marc_fields/subfields work
on them. Design: docs/superpowers/specs/2026-12-13-sbn-import-design.md.
"""

import re

FIELD_END, SUBFIELD, RECORD_END = b"\x1e", b"\x1f", b"\x1d"
# 126 $a positions 0-1: "ad" = disc at 78 rpm, "fu" = cylinder (measured on the sample, #151).
IN_SCOPE_CODES = ("ad", "fu")
SPEED = re.compile(r"(\d+)(?:[.,]\d+)?\s*(?:rpm|giri)", re.IGNORECASE)
CYLINDER = re.compile(r"cilindr", re.IGNORECASE)
# Numbering of a set or a side that 071 ind1 0 $c holds instead of (or after) the label:
# "disco 1", "Disco 2 - lato A", "Lato B", "disco 3, facciate 5 e 6", "parte 2", "1. Teil"
# (all forms counted in the full harvest of 2026-12-13, #151/#164).
SET_NUMBERING = re.compile(r"\s*(?:(?:disco|parte)\s*(?:\d+|[IVX]+)\b.*|(?:lato|lati|facciata|facciate)\b.*"
                           r"|\d+\.\s*teil\b.*|\d+\.?a\s+parte\b.*)", re.IGNORECASE)
TRAILING_NUMBERING = re.compile(r"[,\s]+(?:disco|parte)\s*\d+\.?\s*$", re.IGNORECASE)


def label_part(text: str) -> str | None:
    """The label in text: None for pure numbering, "Columbia, disco 2" -> "Columbia"."""
    if SET_NUMBERING.fullmatch(text):
        return None
    found = TRAILING_NUMBERING.search(text)
    label = (text[:found.start()] if found else text).strip(" ,")
    return label or None


def _record(raw: bytes) -> dict:
    leader = raw[:24].decode("latin-1")
    base = int(leader[12:17])
    directory = raw[24:base - 1]
    record = {"leader": leader, "cf": {}, "df": []}
    for i in range(0, len(directory) - 11, 12):
        tag = directory[i:i + 3].decode("ascii")
        length, start = int(directory[i + 3:i + 7]), int(directory[i + 7:i + 12])
        value = raw[base + start:base + start + length].rstrip(FIELD_END + RECORD_END)
        if tag < "010":
            record["cf"][tag] = value.decode("utf-8", errors="replace")
            continue
        ind = value[:2].decode("utf-8", errors="replace").ljust(2)
        subfields = [[s[:1].decode("ascii", errors="replace"), s[1:].decode("utf-8", errors="replace")]
                     for s in value[2:].split(SUBFIELD) if s]
        record["df"].append([tag, ind[0], ind[1], subfields])
    return record


def parse_iso2709(data: bytes) -> list[dict]:
    """All records of an ISO 2709 file (as yaz-client -m writes it)."""
    records, i = [], 0
    while i + 5 <= len(data):
        if not data[i:i + 5].isdigit():
            break
        n = int(data[i:i + 5])
        records.append(_record(data[i:i + n]))
        i += n
    return records


def _fields(record: dict, tag: str) -> list[list]:
    return [f for f in record.get("df", []) if f[0] == tag]


def _values(field: list, code: str) -> list[str]:
    return [v for c, v in field[3] if c == code]


def in_scope(record: dict) -> bool:
    """78 rpm discs (any material) and cylinders: coded 126 first, 215 free text second."""
    for f in _fields(record, "126"):
        if any(v[:2] in IN_SCOPE_CODES for v in _values(f, "a")):
            return True
    text = " ".join(v for f in _fields(record, "215") for _, v in f[3])
    if CYLINDER.search(text):
        return True
    return any(60 <= int(m.group(1)) <= 100 for m in SPEED.finditer(text))


def level(record: dict) -> str:
    """Leader position 8: "1" disc with side records, "0" disc without, "2" side record."""
    leader = record.get("leader") or ""
    return leader[8] if len(leader) > 8 else ""


def is_disc_level2(record: dict) -> bool:
    """A level-2 record that is a disc of an album set (leader position 7 "m", e.g. njm2),
    not a side record ("a", nja2) (#352)."""
    leader = record.get("leader") or ""
    return level(record) == "2" and leader[7] == "m"


def _bid(value: str) -> str:
    return "".join(value.split("\\")[2:]) if value.startswith("IT\\ICCU\\") else value.replace("\\", "")


def bid(record: dict) -> str:
    """The record's SBN ID as the BID search takes it: IT\\ICCU\\DDS\\1855683 -> DDS1855683."""
    return _bid(record.get("cf", {}).get("001", ""))


def side_ids(record: dict) -> list[str]:
    """BIDs of the side records embedded in the 464 fields ($1 001...)."""
    return [_bid(v[3:]) for f in _fields(record, "464") for v in _values(f, "1") if v.startswith("001")]


def parent_id(record: dict) -> str | None:
    """BID of the disc a side record belongs to (461/463 $1 001...), None for a disc."""
    for tag in ("461", "463"):
        for f in _fields(record, tag):
            for v in _values(f, "1"):
                if v.startswith("001"):
                    return _bid(v[3:])
    return None


def labels_of(record: dict) -> list[str]:
    """Label names the record states (210 $c, 071 ind1 0 $c), brackets and spaces stripped.

    071 ind1 1 (matrix) $c is left out: it sometimes holds the side title instead.
    """
    names = [v for f in _fields(record, "210") for v in _values(f, "c")]
    names += [v for f in _fields(record, "071") if f[1] == "0" for v in _values(f, "c")]
    out = []
    for name in names:
        clean = name.strip().strip("[]").strip()
        clean = label_part(clean) if clean else None
        if clean and clean not in out:
            out.append(clean)
    return out

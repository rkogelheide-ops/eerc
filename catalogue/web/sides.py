"""Layout of a record page: credits shared by all sides once, the rest per side."""

from collections.abc import Sequence
from dataclasses import dataclass

from catalogue.web.credits import authoring, credit_entries, performing
from catalogue.web.model import Statement


@dataclass(frozen=True)
class SideBlock:
    side: str | None
    matrix_raw: str
    recording_id: int | None
    matrix_uncertain: bool
    title: str | None
    date: str | None            # first full date of the side's entries, else the first year
    performers: list[dict]      # credit entries (credits.credit_entries) only this side has
    composers: list[dict]


@dataclass(frozen=True)
class RecordLayout:
    performers: list[dict]      # credit entries every side has
    composers: list[dict]
    sides: list[SideBlock]


def _side_key(s: Statement) -> tuple:
    """Statements of several entries describing the same side share this key."""
    if s.recording_id is not None:
        return ("r", s.recording_id)
    if s.matrix_raw.strip():
        return ("m", s.matrix_raw.strip().casefold())
    if s.side:
        return ("s", s.side)
    return ("e", s.mention_id)


def _date(block: list[Statement]) -> str | None:
    full = next((s.date_text for s in block if s.date_text), None)
    if full:
        return full
    year = next((s.year_from for s in block if s.year_from is not None), None)
    return str(year) if year is not None else None


def _identity(entry: dict) -> tuple:
    return entry["key"], tuple(entry["labels"])


def _split(per_side: list[list[dict]]) -> tuple[list[dict], list[list[dict]]]:
    """(entries every side has, with the sources of all sides; each side's remaining entries)."""
    if not per_side:
        return [], []           # a record whose entries name no side (e.g. DNB reproduction records)
    if len(per_side) == 1:
        return per_side[0], [[]]
    common = set.intersection(*({_identity(e) for e in entries} for entries in per_side))
    shared = {}
    for entries in per_side:
        for e in entries:
            if _identity(e) in common:
                merged = shared.setdefault(_identity(e), {**e, "sources": []})
                merged["sources"] += [src for src in e["sources"] if src not in merged["sources"]]
    rest = [[e for e in entries if _identity(e) not in common] for entries in per_side]
    return list(shared.values()), rest


def record_layout(statements: Sequence[Statement]) -> RecordLayout:
    groups: dict[tuple, list[Statement]] = {}
    for s in statements:
        groups.setdefault(_side_key(s), []).append(s)
    blocks = list(groups.values())
    performers, side_performers = _split([credit_entries(b, performing) for b in blocks])
    composers, side_composers = _split([credit_entries(b, authoring) for b in blocks])
    sides = [
        SideBlock(side=b[0].side, matrix_raw=b[0].matrix_raw, recording_id=b[0].recording_id,
                  matrix_uncertain=b[0].matrix_uncertain, title=b[0].title, date=_date(b),
                  performers=p, composers=c)
        for b, p, c in zip(blocks, side_performers, side_composers)
    ]
    return RecordLayout(performers=performers, composers=composers, sides=sides)

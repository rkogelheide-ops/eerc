"""Layout of a record page: credits shared by all sides once, the rest per side."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from catalogue.disc_sides import titles_match
from catalogue.sides import normalise_side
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
    listen: tuple[str, str | None] | None = None   # (listen_url, access_note) of the side's own copy


@dataclass(frozen=True)
class RecordLayout:
    performers: list[dict]      # credit entries every side has
    composers: list[dict]
    sides: list[SideBlock]
    missing_side: str | None = None   # "A"/"B": every block has a letter and this one is missing
    single_sided: bool = False        # a source says the disc has one playing side only


def _side_key(s: Statement) -> tuple:
    """Statements of several entries describing the same side share this key."""
    if s.recording_id is not None:
        return ("r", s.recording_id)
    if s.matrix_raw.strip():
        return ("m", s.matrix_raw.strip().casefold())
    if s.side:
        return ("s", normalise_side(s.side) or s.side)
    return ("e", s.mention_id)


def _date(block: list[Statement]) -> str | None:
    full = next((s.date_text for s in block if s.date_text), None)
    if full:
        return full
    year = next((s.year_from for s in block if s.year_from is not None), None)
    return str(year) if year is not None else None


def _listen(block: list[Statement]) -> tuple[str, str | None] | None:
    """First copy with a listen URL among the block's statements, unrestricted copies first."""
    copies = [c for s in block for c in s.copies if c.listen_url]
    copies.sort(key=lambda c: c.access_note is not None)    # stable: statement order otherwise
    return (copies[0].listen_url, copies[0].access_note) if copies else None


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
                if e.get("derived_from") is None:
                    merged["derived_from"] = None   # one side credits it itself: not marked as derived (#129)
                merged["sources"] += [src for src in e["sources"] if src not in merged["sources"]]
    rest = [[e for e in entries if _identity(e) not in common] for entries in per_side]
    return list(shared.values()), rest


def _blocks(statements: Sequence[Statement]) -> list[list[Statement]]:
    """Statements sharing a recording id or a scope-free matrix key form one block (chains join);
    entries without a matrix are placed by their titles and letters (_place), the others group by
    _side_key. Blocks are ordered by their first statement."""
    parent: dict[tuple, tuple] = {}

    def find(x: tuple) -> tuple:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def identities(s: Statement) -> list[tuple]:
        ids = []
        if s.recording_id is not None:
            ids.append(("r", s.recording_id))
        if s.side_key is not None:
            ids.append(("k", s.side_key))
        return ids or [_side_key(s)]

    to_place: dict[tuple[str, str], dict[str, list[Statement]]] = {}      # entry -> letter -> statements
    rest = []
    for s in statements:
        letter = normalise_side(s.side)
        if letter and _matrixless(s):
            to_place.setdefault((s.source_code, s.external_id), {}).setdefault(letter, []).append(s)
        else:
            rest.append(s)
    for s in rest:
        ids = identities(s)
        for other in ids[1:]:
            parent[find(other)] = find(ids[0])
        find(ids[0])
    groups: dict[tuple, list[Statement]] = {}
    for s in rest:
        groups.setdefault(find(identities(s)[0]), []).append(s)
    blocks = list(groups.values())
    for sides in to_place.values():
        _place(sides, blocks)
    order = {s.mention_id: n for n, s in enumerate(statements)}
    return sorted(blocks, key=lambda block: min(order[s.mention_id] for s in block))


def _matrixless(s: Statement) -> bool:
    return s.recording_id is None and s.side_key is None and not s.matrix_raw.strip()


def _place(sides: dict[str, list[Statement]], blocks: list[list[Statement]]) -> None:
    """Add the matrix-less sides of one entry (letter -> statements) to the blocks they belong to.

    Sources may letter the sides the other way round (#254), so the title decides, and the letter only
    where the title names no block or several. A side that fits nowhere becomes a block of its own."""
    def free(letter: str) -> list[list[Statement]]:
        """Not the block that holds the entry's other side."""
        entry = sides[letter][0]
        return [b for b in blocks if not any(
            (s.source_code, s.external_id) == (entry.source_code, entry.external_id)
            and normalise_side(s.side) not in (None, letter) for s in b)]

    def fitting(letter: str) -> list[list[Statement]]:
        return [b for b in free(letter) if any(titles_match(s.title, t.title) for s in sides[letter] for t in b)]

    def only(candidates: list[list[Statement]]) -> list[Statement] | None:
        """The one candidate with a matrix, else the one lettered candidate without."""
        with_matrix = [b for b in candidates if not all(_matrixless(s) for s in b)]
        without = [b for b in candidates if all(_matrixless(s) for s in b) and _block_letter(b)]
        return next((kind[0] for kind in (with_matrix, without) if len(kind) == 1), None)

    left = []
    for letter, side in sides.items():
        block = only(fitting(letter))
        if block is None:
            left.append(letter)
        else:
            block.extend(side)
    for letter in left:
        block = only([b for b in fitting(letter) or free(letter) if _block_letter(b) == letter])
        if block is None:
            blocks.append(list(sides[letter]))
        else:
            block.extend(sides[letter])


def _block_letter(block: list[Statement]) -> str | None:
    """A certain letter beats an uncertain one, then the most frequent, then the first. Statements
    without a matrix count only when no other has a letter: their source may letter the sides the
    other way round."""
    letters = [(normalise_side(s.side), s.side_uncertain, _matrixless(s)) for s in block]
    letters = [x for x in letters if x[0]]
    letters = [x for x in letters if not x[2]] or letters
    certain = [letter for letter, unsure, _ in letters if not unsure]
    pool = certain or [letter for letter, _, _ in letters]
    if not pool:
        return None
    counts = Counter(pool)
    return max(counts, key=lambda letter: (counts[letter], -pool.index(letter)))


def record_layout(statements: Sequence[Statement]) -> RecordLayout:
    blocks = _blocks(statements)
    performers, side_performers = _split([credit_entries(b, performing) for b in blocks])
    composers, side_composers = _split([credit_entries(b, authoring) for b in blocks])
    # A digitised copy holds the whole record, so every side offers the first copy of its record
    # (a merged disc's other record has its own copies and its own sides).
    by_record: dict[tuple[str, str], list[Statement]] = {}
    for s in statements:
        by_record.setdefault((s.source_code, s.external_id), []).append(s)
    listen = [_listen(by_record[(b[0].source_code, b[0].external_id)]) for b in blocks]
    sides = [
        SideBlock(side=_block_letter(b) or b[0].side, matrix_raw=b[0].matrix_raw, recording_id=b[0].recording_id,
                  matrix_uncertain=b[0].matrix_uncertain, title=b[0].title, date=_date(b),
                  performers=p, composers=c, listen=ln)
        for b, p, c, ln in zip(blocks, side_performers, side_composers, listen)
    ]
    # Only blocks whose side is exactly "A" or "B" count as letters; odd tokens keep their raw value.
    lettered = all(side.side in ("A", "B") for side in sides)
    if lettered:
        sides = sorted(sides, key=lambda side: side.side)
    single_sided = any(s.side_raw == "215 monoface" for s in statements)
    letters = {side.side for side in sides}
    missing = None
    if sides and lettered and not single_sided and len(sides) == 1:
        missing = "B" if letters == {"A"} else "A"
    return RecordLayout(performers=performers, composers=composers, sides=sides,
                        missing_side=missing, single_sided=single_sided)

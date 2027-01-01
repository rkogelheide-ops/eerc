"""Discs: records of one label family and number."""

from collections.abc import Iterator

from pilot.model import KNOWN, OPEN, Raw
from pilot.tasks.common import (PERFORMERS, SIZE, Mention, Paths, all_pairs, by_chance, disc_file, load_mentions,
                                without_empty)
from rebuild.lab.files import Export


def _prepare(export: Export, paths: Paths) -> None:
    """numbered: the records with exactly one number, and their disc in the run of lab-discs."""
    export.db.execute(
        "create table if not exists numbered as select i.*, r.source, d.disc_id from (select record_id,"
        " min(family || '|' || catalog_body) number from issue where not uncertain and family is not null and catalog_body is not null"
        " group by 1 having count(distinct family || '|' || catalog_body) = 1) i join record r using (record_id)"
        f" join {disc_file(paths, 'discs')} d using (record_id)")


OPEN_NUMBERS = ("select number, list(record_id order by record_id) records from numbered group by 1"
                " having count(*) {} and count(distinct source) > 1 and count(distinct disc_id) > 1")


def _entry(mentions: list[Mention], show_matrix: bool) -> dict:
    return {"source": mentions[0].record[0], "label_and_number": mentions[0].numbers, "sides": [
        without_empty({"side": m.side, "title": m.title, "matrix": m.matrix if show_matrix else None,
                       "performers": m.names(PERFORMERS)}) for m in mentions]}


def _by_record(export: Export, records: list[int]) -> dict[int, list[Mention]]:
    found = export.db.execute("select record_id, list(mention_id order by side nulls last, mention_id) from mention"
                              " where record_id in (select unnest($1::bigint[])) group by 1", [records]).fetchall()
    mentions = load_mentions(export, [m for _, ids in found for m in ids])
    return {record: [mentions[m] for m in ids] for record, ids in found}


def open_groups(export: Export, paths: Paths, seed: int, limit: int) -> Iterator[Raw]:
    _prepare(export, paths)
    chosen = export.db.execute(f"select * from ({OPEN_NUMBERS.format(SIZE)}) order by {by_chance('number', seed)} limit {limit}").fetchall()
    everything = [r for _, records in chosen for r in records]
    sides = _by_record(export, everything)
    where = {r: (source, disc) for r, source, disc in export.db.execute(
        "select record_id, source, disc_id from numbered where record_id in (select unnest($1::bigint[]))", [everything]).fetchall()}
    for _, records in chosen:
        records = [r for r in records if r in sides]
        scored = [(a, b) for a, b in all_pairs(len(records))
                  if all(x != y for x, y in zip(where[records[a]], where[records[b]]))]      # other source, other disc
        if scored:
            yield Raw(OPEN, [_entry(sides[r], True) for r in records], [[sides[r][0].record] for r in records], scored)


def known_groups(export: Export, paths: Paths, seed: int, limit: int) -> Iterator[Raw]:
    """Two records joined by their matrices. No group here holds different discs: differing matrices do not prove them (spec)."""
    pairs = export.db.execute(
        f"select a, b from {disc_file(paths, 'pairs')} where verdict = 'join' and joined and other_sources"
        f" order by {by_chance("(a || '-' || b)", seed)} limit {limit}").fetchall()
    sides = _by_record(export, [r for pair in pairs for r in pair])
    for a, b in pairs:
        if a in sides and b in sides:
            matrices = [m.matrix for r in (a, b) for m in sides[r] if m.matrix]
            yield Raw(KNOWN, [_entry(sides[r], False) for r in (a, b)], [[sides[r][0].record] for r in (a, b)], [(0, 1)],
                      truth={0: "disc", 1: "disc"}, hidden={0: matrices, 1: matrices})


def numbers(export: Export, paths: Paths) -> dict[str, int]:
    _prepare(export, paths)
    one = lambda sql: export.db.execute(sql).fetchone()[0]      # noqa: E731
    pairs = f"{disc_file(paths, 'pairs')} where verdict = 'join' and joined and other_sources"
    return {"open_groups": one(f"select count(*) from ({OPEN_NUMBERS.format(SIZE)})"),
            "too_large": one(f"select count(*) from ({OPEN_NUMBERS.format('> 12')})"),
            "known_pairs": one(f"select count(*) from {pairs}"),
            "in_one_group": one(f"select count(*) from (select a, b from {pairs}) p join numbered x on x.record_id = a"
                                " join numbered y on y.record_id = b where x.number = y.number")}

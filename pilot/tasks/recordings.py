"""Recordings: entries with one title and a shared performer, at least one of them without a recording."""

from collections.abc import Iterator
from random import Random

from pilot.model import KNOWN, OPEN, Raw
from pilot.tasks.common import (PERFORMERS, SIZE, TITLE_KEY, Mention, Paths, all_pairs, by_chance, load_mentions,
                                without_empty)
from rebuild.lab.files import Export, quoted


def _prepare(export: Export) -> None:
    """sung: one row per set of entries with the same title and a shared performer; a second shared
    performer with the same entries makes no second row."""
    db = export.db
    db.execute(f"create table if not exists titled as select mention_id, record_id, hash({TITLE_KEY.format('title')}) t,"
               " merged_recording_id r, confirmed and coalesce(matrix_raw, '') <> '' proven from mention"
               " where length(title) >= 8 and not contains(title, ' / ')")
    db.execute("create table if not exists singer as select distinct mention_id, person_id p from credit where method = 'authority'"
               f" and category in {PERFORMERS[:5]} and person_id not in"
               " (select person_id from person where name ilike '%unknown%' or name ilike '%no artist%' or kind = 'placeholder')")
    db.execute("create table if not exists sung as select min(t || ':' || p) id, mentions, any_value(n) n, any_value(bare) bare,"
               " any_value(proven) proven, any_value(recordings) recordings from (select t, p,"
               " list(mention_id order by mention_id) mentions, count(*) n, count(*) - count(r) bare, bool_and(r is not null and proven) proven,"
               " count(distinct r) recordings from titled join singer using (mention_id) group by t, p"
               " having count(distinct record_id) > 1 and count(*) <= 200) group by mentions")


def _entry(mention: Mention, released: dict[str, str], show_matrix: bool = True) -> dict:
    source, external = mention.record
    return without_empty({"source": source, "title": mention.title, "performers": mention.names(PERFORMERS),
                          "label_and_number": mention.numbers, "side": mention.side,
                          "matrix": mention.matrix if show_matrix else None,
                          "released": released.get(external) if source == "discogs" else None})


def _released(export: Export, paths: Paths, mentions: dict[int, Mention]) -> dict[str, str]:
    """The year or date Discogs gives for a release. The other sources would have to be parsed one by one."""
    ids = sorted({m.record[1] for m in mentions.values() if m.record[0] == "discogs"})
    return dict(export.db.execute(
        f"select id, released from read_ndjson({quoted(paths.discogs)}, columns = {{id: 'VARCHAR', released: 'VARCHAR'}})"
        " where released is not null and id in (select unnest($1::varchar[]))", [ids]).fetchall())


def _groups(export: Export, paths: Paths, where: str, seed: int, limit: int) -> Iterator[list[tuple[Mention, dict[str, str]]]]:
    chosen = [m for m, in export.db.execute(
        f"select mentions from sung where {where} order by {by_chance('id', seed)} limit {limit}").fetchall()]
    mentions = load_mentions(export, [m for group in chosen for m in group])
    released = _released(export, paths, mentions)
    for group in chosen:
        yield [mentions[m] for m in group], released


def open_groups(export: Export, paths: Paths, seed: int, limit: int) -> Iterator[Raw]:
    _prepare(export)
    for group, released in _groups(export, paths, f"n {SIZE} and bare > 0", seed, limit):
        yield Raw(OPEN, [_entry(m, released) for m in group], [[m.record] for m in group],
                  [(a, b) for a, b in all_pairs(len(group)) if None in (group[a].recording, group[b].recording)])


def known_groups(export: Export, paths: Paths, seed: int, limit: int) -> Iterator[Raw]:
    _prepare(export)
    for several in ("recordings = 1", "recordings > 1"):
        for group, released in _groups(export, paths, f"n {SIZE} and proven and {several}", seed, limit):
            bare = Random(f"{seed}:{group[0].id}").randrange(len(group))
            yield Raw(KNOWN, [_entry(m, released, i != bare) for i, m in enumerate(group)], [[m.record] for m in group],
                      [pair for pair in all_pairs(len(group)) if bare in pair],
                      truth={i: str(m.recording) for i, m in enumerate(group)}, hidden={bare: [group[bare].matrix]})


def numbers(export: Export, paths: Paths) -> dict[str, int]:
    _prepare(export)
    one = lambda sql: export.db.execute(sql).fetchone()[0]      # noqa: E731
    return {"open_groups": one(f"select count(*) from sung where n {SIZE} and bare > 0"),
            "too_large": one("select count(*) from sung where n > 12 and bare > 0"),
            "known_pairs": one("select count(*) from (select r from titled where proven and r is not null group by 1"
                               " having count(distinct record_id) > 1)"),
            "in_one_group": one("select count(distinct r) from (select r from titled join singer using (mention_id)"
                                " where proven and r is not null group by r, t, p having count(distinct record_id) > 1)")}

"""Persons: EERC entries of one name, described by the credits that carry an authority ID in the source."""

import re
from collections.abc import Iterator

from pilot.model import KNOWN, OPEN, Raw
from pilot.tasks.common import (AUTHORS, PERFORMERS, SIZE, Mention, Paths, all_pairs, by_chance, distinct, load_mentions,
                                records_of, without_empty)
from rebuild.lab.files import Export

TITLES = 8
# Different GND or Wikidata IDs alone do not prove different persons: SLUB has a second Tchaikovsky
# (#406), SBN three times the tenor Martinelli. Discogs numbers namesakes on purpose, so it has to
# credit all of them.
NAMESAKES = "different and ln in (select ln from separated)"
NUMBER = re.compile(r"\s*\(\d+\)$")     # "Franz Huber (2)": how Discogs numbers them, which is the answer
GIVES_DATES = "dnb"         # its person records (GND) hold the life dates


def _prepare(export: Export) -> None:
    """linked: the credits by authority ID of persons, with the source."""
    export.db.execute("create table if not exists linked as select c.mention_id, c.person_id, c.name, c.category, r.source from credit c"
                      " join mention using (mention_id) join record r using (record_id)"
                      " where c.method = 'authority' and c.person_id is not null")
    export.db.execute("create table if not exists namesake as select lower(name) ln, list(person_id order by person_id) ids,"
                      " count(distinct gnd) = count(*) or count(distinct wikidata) = count(*) different from person"
                      " where person_id in (select person_id from linked) group by 1 having count(*) > 1")
    export.db.execute("create table if not exists separated as select ln from (select ln, len(ids) n, unnest(ids) person_id from namesake"
                      " where different) join (select distinct person_id, source from linked where source = 'discogs') using (person_id)"
                      " group by ln, source having count(*) = any_value(n)")


class _Portraits:
    """The entries of persons, each from all sources or from one."""

    def __init__(self, export: Export, persons: list[int], seed: int) -> None:
        self.people = {p: rest for p, *rest in export.db.execute(
            "select person_id, kind, birth, death from person where person_id in (select unnest($1::bigint[]))", [persons]).fetchall()}
        self.rows = {}
        for p, source, n, names, roles, ids in export.db.execute(
                "select person_id, source, count(distinct mention_id), list(distinct name order by name)[:5],"
                " list(distinct category order by category),"
                f" list(distinct mention_id order by hash(mention_id || ':{int(seed)}'), mention_id)[:{TITLES}]"
                " from linked where person_id in (select unnest($1::bigint[])) group by 1, 2 order by 1, 2", [persons]).fetchall():
            self.rows.setdefault(p, {})[source] = (n, names, roles, ids)
        self.mentions = load_mentions(export, [m for s in self.rows.values() for row in s.values() for m in row[3]])

    def entry(self, person: int, sources: list[str], dates: bool, numbered: bool) -> tuple[dict, list[tuple[str, str]]]:
        rows = [self.rows[person][s] for s in sources]
        kind, birth, death = self.people[person]
        plain = (lambda name: name) if numbered else (lambda name: NUMBER.sub("", name))
        names = {plain(name).casefold() for row in rows for name in row[1]}
        shown: list[Mention] = []
        for position in range(TITLES):              # in turn from each source
            shown += [self.mentions[row[3][position]] for row in rows if position < len(row[3])]
        shown = shown[:TITLES]
        others = lambda m: distinct((n for n in map(plain, m.names(PERFORMERS + AUTHORS)) if n.casefold() not in names), 5)      # noqa: E731
        return without_empty({
            "kind": kind, "birth": birth if dates else None, "death": death if dates else None,
            "names_as_credited": distinct((plain(n) for row in rows for n in row[1]), 6),
            "roles": sorted({r for row in rows for r in row[2]}), "sources": sources,
            "number_of_credits": sum(row[0] for row in rows),
            "titles": [without_empty({"title": m.title, "with": others(m)}) for m in shown]}), records_of(shown)


def _same_name(export: Export, where: str, seed: int, limit: int, kind: str) -> Iterator[Raw]:
    chosen = [ids for ids, in export.db.execute(f"select ids from namesake where len(ids) {SIZE} and {where}"
                                                f" order by {by_chance('ln', seed)} limit {limit}").fetchall()]
    portraits = _Portraits(export, [p for ids in chosen for p in ids], seed)
    for ids in chosen:
        sources = [sorted(portraits.rows[p]) for p in ids]
        entries = [portraits.entry(p, s, GIVES_DATES in s or kind == OPEN, kind == OPEN) for p, s in zip(ids, sources)]
        yield Raw(kind, [e for e, _ in entries], [r for _, r in entries], all_pairs(len(ids)),
                  truth=None if kind == OPEN else {i: str(p) for i, p in enumerate(ids)})


def open_groups(export: Export, paths: Paths, seed: int, limit: int) -> Iterator[Raw]:
    _prepare(export)
    yield from _same_name(export, "true", seed, limit, OPEN)


def known_groups(export: Export, paths: Paths, seed: int, limit: int) -> Iterator[Raw]:
    _prepare(export)
    yield from _same_name(export, NAMESAKES, seed, limit, KNOWN)
    chosen = [p for p, in export.db.execute(
        "select person_id from linked group by 1 having count(distinct source) > 1"
        f" order by {by_chance('person_id', seed)} limit {limit}").fetchall()]
    portraits = _Portraits(export, chosen, seed)
    alone = {p for p, in export.db.execute(
        "select person_id from person where person_id in (select unnest($1::bigint[])) and lower(name) in"
        " (select lower(name) from person group by 1 having count(*) = 1)", [chosen]).fetchall()}
    for person in chosen:
        sources = sorted(portraits.rows[person])
        entries = [portraits.entry(person, [s], s == GIVES_DATES, False) for s in sources]
        pairs = all_pairs(len(entries))
        yield Raw(KNOWN, [e for e, _ in entries], [r for _, r in entries], pairs,
                  truth={i: str(person) for i in range(len(entries))}, rule=pairs if person in alone else [])


def numbers(export: Export, paths: Paths) -> dict[str, int]:
    _prepare(export)
    one = lambda sql: export.db.execute(sql).fetchone()[0]      # noqa: E731
    return {"open_groups": one(f"select count(*) from namesake where len(ids) {SIZE}"),
            "too_large": one("select count(*) from namesake where len(ids) > 12"),
            "known_pairs": one("select count(*) from (select person_id from linked group by 1 having count(distinct source) > 1)"),
            "in_one_group": one("select count(distinct person_id) from (select person_id from linked group by person_id, lower(name)"
                                " having count(distinct source) > 1)")}

"""What the four tasks share: reading entries from the export and describing them."""

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from pilot.model import MAX_ENTRIES
from rebuild.lab.files import Export, quoted

AUTHORS = ("author", "composer", "lyricist", "arranger")
PERFORMERS = ("performer", "vocal", "ensemble", "instrumental", "conductor", "accompanist")
SHOWN_NAMES = 12            # of each kind per entry; an orchestra's full line-up adds nothing
SIZE = f"between 2 and {MAX_ENTRIES}"
# The main title without punctuation. Unlike works.text.normalize it keeps Cyrillic titles.
TITLE_KEY = "trim(regexp_replace(lower(split_part({}, ' : ', 1)), '[^\\p{{L}}0-9]+', ' ', 'g'))"


@dataclass(frozen=True)
class Paths:
    discs: Path         # a finished run of lab-discs on the same export
    gnd: Path           # gnd-musical-works.jsonl.gz
    discogs: Path       # discogs_shellac_v2.jsonl
    cache: Path         # files that are built once


def by_chance(column: str, seed: int) -> str:
    """An SQL order that is random, but the same for the same seed."""
    return f"hash({column} || ':{int(seed)}'), {column}"


def all_pairs(n: int) -> list[tuple[int, int]]:
    return list(combinations(range(n), 2))


def without_empty(facts: dict) -> dict:
    return {name: value for name, value in facts.items() if value not in (None, "", [], {})}


def distinct(values: Iterable, limit: int | None = None) -> list:
    return list(dict.fromkeys(v for v in values if v))[:limit]


@dataclass
class Mention:
    """One entry of a source: a side or a title of a record."""
    id: int
    record: tuple[str, str]             # source, external ID
    title: str
    side: str | None
    matrix: str | None
    recording: int | None
    numbers: list[str]                  # "Odeon O-1234" as written
    credits: list[tuple[str, str]]      # (name as credited, role category)

    def names(self, categories: Iterable[str]) -> list[str]:
        return distinct((name for name, category in self.credits if category in categories), SHOWN_NAMES)


def load_mentions(export: Export, ids: Iterable[int]) -> dict[int, Mention]:
    """The entries with these IDs."""
    db, wanted = export.db, [sorted(set(ids))]
    chosen = "(select unnest($1::bigint[]))"
    credits, numbers = {}, {}
    for mention, name, category in db.execute(
            f"select mention_id, name, category from credit where mention_id in {chosen} and name is not null"
            " order by mention_id, position", wanted).fetchall():
        credits.setdefault(mention, []).append((name, category))
    for record, number in db.execute(
            "select distinct record_id, trim(concat_ws(' ', label_raw, catalog_raw)) from issue where record_id in"
            f" (select record_id from mention where mention_id in {chosen}) order by all", wanted).fetchall():
        numbers.setdefault(record, []).append(number)
    return {m: Mention(m, (source, external), title or "", side, matrix or None, recording,
                       distinct(numbers.get(record, ())), credits.get(m, []))
            for m, record, source, external, title, side, matrix, recording in db.execute(
                "select mention_id, record_id, source, external_id, title, side, matrix_raw, merged_recording_id"
                f" from mention join record using (record_id) where mention_id in {chosen} order by 1", wanted).fetchall()}


def credited(mentions: Iterable[Mention], categories: Iterable[str]) -> list[dict]:
    """Names with their roles, the most frequent first."""
    roles, count = {}, {}
    for mention in mentions:
        for name, category in mention.credits:
            if category in categories:
                roles.setdefault(name, {})[category] = None
                count[name] = count.get(name, 0) + 1
    return [{"name": name, "roles": list(roles[name])} for name in sorted(count, key=count.get, reverse=True)[:SHOWN_NAMES]]


def records_of(mentions: Iterable[Mention], limit: int = 5) -> list[tuple[str, str]]:
    return distinct((m.record for m in mentions), limit)


def disc_file(paths: Paths, name: str) -> str:
    return f"read_parquet({quoted(paths.discs / f'{name}.parquet')})"

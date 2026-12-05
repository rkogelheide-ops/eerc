"""Disc merge: group the two sides of one physical disc under one disc.

docs/superpowers/specs/2026-12-05-disc-merge-design.md, "Findings in the raw data" and
"Side links (the rule)".

DNB and SLUB catalogue each side of a disc as its own record. A side link joins two such
records of the same source:

    DNB    MARC 777 "Erscheint mit", subfield w "(DE-101)<external_id>", names the other side
           (counted in both directions, also when the other record has no 777 back)
    SLUB   two records share a shelfmark: the payload.view entry starting "Fon-SNP-", split
           on " & ", trimmed (a range "Fon-SNP-A 246 - Fon-SNP-A 261" is one value)

This module reads the records (load_sides) and the links between them (load_links). Withdrawn
records are included, so the discs stay stable. A record's own disc is
coalesce(own_disc_id, disc_id). The links are extracted in SQL; the pairs are built in Python.

Usage: python -m catalogue.disc_merge [--dry-run] [--limit N]   (the command line follows
with the merge job; uses CATALOGUE_DATABASE_URL)
"""

import logging
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations

log = logging.getLogger("catalogue.disc_merge")

SHELFMARK_PREFIX = "Fon-SNP-"
ORDER_SUFFIX = " (Bestellnummer)"


@dataclass(frozen=True)
class Side:
    record_id: int
    source: str                  # 'dnb' or 'slub'
    own_disc: int                # coalesce(own_disc_id, disc_id)
    disc: int                    # disc_id: the disc the record was imported with
    label_ids: frozenset[int]    # registered labels of its disc issues (unregistered ones left out)
    order_no: str | None         # SLUB "Bestellnummer"; None for DNB
    external_id: str


SIDES_SQL = """
  select r.id, s.code source, coalesce(r.own_disc_id, r.disc_id) own_disc, r.disc_id disc, r.external_id,
         coalesce((select array_agg(distinct i.label_id) from record_issue i
                   where i.source_record_id = r.id and i.kind = 'disc' and i.label_id is not null), '{}') labels,
         case when s.code = 'slub' then
           (select btrim(left(v.e, length(v.e) - length(%(suffix)s)))
            from jsonb_array_elements_text(case when jsonb_typeof(r.payload -> 'view') = 'array'
                                                then r.payload -> 'view' else '[]'::jsonb end)
                 with ordinality v(e, n)
            where v.e like '%%' || %(suffix)s order by v.n limit 1) end order_no
  from source_record r join source s on s.id = r.source_id
  where s.code in ('dnb', 'slub')
  order by r.id
  limit %(limit)s"""

DNB_LINKS_SQL = """
  select r.id, t.external_id target_ext, t.id target_id
  from source_record r
  cross join lateral jsonb_array_elements(case when jsonb_typeof(r.payload -> 'df') = 'array'
                                               then r.payload -> 'df' else '[]'::jsonb end) f
  cross join lateral jsonb_array_elements(case when jsonb_typeof(f -> 3) = 'array'
                                               then f -> 3 else '[]'::jsonb end) sub
  left join source_record t on t.source_id = r.source_id
       and t.external_id = substring(sub ->> 1 from '^\\(DE-101\\)(.*)$')
  where r.source_id = (select id from source where code = 'dnb')
    and f ->> 0 = '777' and sub ->> 0 = 'w' and (sub ->> 1) ~ '^\\(DE-101\\)'"""

SLUB_SHELFMARKS_SQL = """
  select distinct r.id, btrim(m) shelfmark
  from source_record r
  cross join lateral jsonb_array_elements_text(case when jsonb_typeof(r.payload -> 'view') = 'array'
                                                    then r.payload -> 'view' else '[]'::jsonb end) v
  cross join lateral regexp_split_to_table(v, ' & ') m
  where r.source_id = (select id from source where code = 'slub')
    and v like %(prefix)s || '%%' and btrim(m) like %(prefix)s || '%%'"""


def load_sides(conn, limit: int | None = None) -> dict[int, Side]:
    """All DNB and SLUB records by id, withdrawn ones included; limit: only the first N by id."""
    rows = conn.execute(SIDES_SQL, {"suffix": ORDER_SUFFIX, "limit": limit}).fetchall()
    return {r["id"]: Side(r["id"], r["source"], r["own_disc"], r["disc"], frozenset(r["labels"]),
                          r["order_no"], r["external_id"]) for r in rows}


def load_links(conn, sides: dict[int, Side]) -> tuple[set[tuple[int, int]], int]:
    """Undirected side links (a, b) with a < b, both in sides; and the DNB links whose target is no DNB record."""
    pairs: set[tuple[int, int]] = set()
    missing = 0
    for r in conn.execute(DNB_LINKS_SQL):
        if r["target_id"] is None:
            if r["id"] in sides:
                missing += 1
        elif r["id"] != r["target_id"] and r["id"] in sides and r["target_id"] in sides:
            pairs.add((min(r["id"], r["target_id"]), max(r["id"], r["target_id"])))
    by_shelfmark: dict[str, set[int]] = defaultdict(set)
    for r in conn.execute(SLUB_SHELFMARKS_SQL, {"prefix": SHELFMARK_PREFIX}):
        if r["id"] in sides:
            by_shelfmark[r["shelfmark"]].add(r["id"])
    for ids in by_shelfmark.values():
        pairs.update(combinations(sorted(ids), 2))
    log.info("%d side links, %d DNB links to missing records", len(pairs), missing)
    return pairs, missing

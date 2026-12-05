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
from collections.abc import Iterable, Mapping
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


@dataclass(frozen=True)
class Grouping:
    merged: list[tuple[int, ...]]                   # record ids per disc, sorted; groups by min id
    unmerged: dict[str, list[tuple[int, ...]]]      # reason ('size', 'cross_label', 'decision') -> groups


def _components(ids: Iterable[int], edges: Iterable[tuple[int, int]]) -> list[tuple[int, ...]]:
    """Connected components (union-find) with more than one record, sorted by min id."""
    parent = {i: i for i in ids}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        parent[find(a)] = find(b)
    comps: dict[int, list[int]] = defaultdict(list)
    for i in sorted(parent):
        comps[find(i)].append(i)
    return sorted((tuple(c) for c in comps.values() if len(c) > 1), key=lambda c: c[0])


def group_sides(sides: Mapping[int, Side], links: Iterable[tuple[int, int]],
                rejected: set[frozenset[int]], confirmed: set[frozenset[int]]) -> Grouping:
    """Decide which records become one disc: pairs of the same source, linked or confirmed."""
    edges = [(a, b) for a, b in links if a in sides and b in sides and sides[a].source == sides[b].source]
    for pair in confirmed:
        if len(pair) == 2:
            a, b = sorted(pair)
            if a in sides and b in sides and sides[a].source == sides[b].source:
                edges.append((a, b))
    merged: list[tuple[int, ...]] = []
    unmerged: dict[str, list[tuple[int, ...]]] = defaultdict(list)
    for comp in _components(sides, edges):
        members = set(comp)
        if any(pair <= members for pair in rejected):
            unmerged["decision"].append(comp)
            continue
        if len(comp) == 2:
            parts = [comp]
        elif sides[comp[0]].source == "slub":
            by_order: dict[object, list[int]] = defaultdict(list)
            for r in comp:
                # a missing order number is not an equal one: such a record stays on its own
                key = sides[r].order_no if sides[r].order_no is not None else ("none", r)
                by_order[key].append(r)
            parts = sorted((tuple(p) for p in by_order.values()), key=lambda p: p[0])
        else:
            parts = [comp]
        for part in parts:
            if len(part) != 2:
                unmerged["size"].append(part)
                continue
            a, b = (sides[r].label_ids for r in part)
            if a and b and not a & b:
                unmerged["cross_label"].append(part)
            else:
                merged.append(part)
    merged.sort(key=lambda g: g[0])
    return Grouping(merged, dict(unmerged))


def assign_discs(sides: Mapping[int, Side], merged: Iterable[tuple[int, ...]]) -> dict[int, int]:
    """Desired disc id per record. A merged group keeps a disc id that at least two of its members
    share and one of them owns (the existing survivor); else it takes the lowest own disc id.
    Records outside merged groups get their own disc."""
    result = {r: s.own_disc for r, s in sides.items()}
    for group in merged:
        owns = {sides[r].own_disc for r in group}
        counts: dict[int, int] = defaultdict(int)
        for r in group:
            counts[sides[r].disc] += 1
        kept = {d for d, n in counts.items() if n >= 2} & owns
        survivor = min(kept) if kept else min(owns)
        for r in group:
            result[r] = survivor
    return result

"""Disc merge: put the records of one physical disc on one disc, in two stages.

Stage 1 (v1, docs/superpowers/specs/2026-12-05-disc-merge-design.md, "Findings in the raw
data" and "Side links (the rule)") groups the side records of one disc within DNB and SLUB.
Stage 2 (v2, docs/superpowers/specs/2026-12-05-disc-merge-v2-design.md, "Units" to "Job and
report") joins copies of the same disc within and across all sources.

Stage 1. DNB and SLUB catalogue each side of a disc as its own record. A side link joins two such
records of the same source:

    DNB    MARC 777 "Erscheint mit", subfield w "(DE-101)<external_id>", names the other side
           (counted in both directions, also when the other record has no 777 back)
    SLUB   two records share a shelfmark: the payload.view entry starting "Fon-SNP-", split
           on " & ", trimmed, a trailing " (...)" such as " (Signatur)" removed (a range "Fon-SNP-A 246 - Fon-SNP-A 261" is one value)

This module reads the records of all sources (load_sides) and the links between them
(load_links). Withdrawn records are included, so the discs stay stable. A record's own disc is
coalesce(own_disc_id, disc_id). The links are extracted in SQL; the pairs are built in Python.

Stage 2. A unit is a stage-1 group or a single record no stage-1 group holds (_units). Its
disc keys are coalesce(family, 'label:' || label_id) || '#' || catalog_body of its certain disc
issues; its sides are its mentions, identified by recording id and by the recording's matrix key
without the label scope ("lindstrom|KI|1067|" -> "KI|1067|"; none for a "raw:" key, which
keeps its recording id). Units that share a disc key become one disc when their sides agree
completely (catalogue.disc_copies, group_copies): by their matrices ("join"), when two spellings of a
matrix on one side count once ("join_spellings"), or by title where a matrix is missing
("join_titles", catalogue.disc_sides). The others are counted by reason: pairs as different, one_side,
side_count, matrix_differs, numbers_differ, titles_fit_both_ways, one_title, titles_differ or
not_comparable (not two titled sides each), groups as contradiction, several_numbers, decision or
key_too_large. Units without a disc key shared with
another unit can never join and are not built.

build() puts the records of a merged group on one disc (assign_discs) and keeps the disc the
record had before any merge in own_disc_id, so a hand rejection or a changed rule moves it back.
Old disc ids of merged-away discs resolve through disc_redirect (sync_redirects). Discs are
never deleted. The job is rerunnable: it writes only records whose disc changes, in batches
with one commit each.

Hand decisions: disc_match_decision rows of two records of the same source ('rejected' keeps
a group apart, 'confirmed' joins two records without a link) apply to stage 1. In stage 2 a
rejection of any source pair keeps two units apart, and a confirmation between records of two
units (across sources, or of one source when stage 1 did not join them) joins them without the rule.

Usage: python -m catalogue.disc_merge [--dry-run] [--limit N] [--batch-size N]
(job `merge-discs`; uses CATALOGUE_DATABASE_URL; prints the report)
"""

import logging
import random
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import combinations
from typing import Protocol

from catalogue.db import connect, pipeline_lock
from catalogue.disc_copies import CopyGrouping, Unit, doubtful_joins, group_copies
from catalogue.disc_sides import Identity, sides_of
from catalogue.figures import refresh_figures
from catalogue.matrix import scope_free_key
from catalogue.progress import Progress

log = logging.getLogger("catalogue.disc_merge")

SHELFMARK_PREFIX = "Fon-SNP-"
ORDER_SUFFIX = " (Bestellnummer)"


@dataclass(frozen=True)
class Side:
    record_id: int
    source: str                  # source code: 'dnb', 'slub', 'bnf', 'discogs'
    own_disc: int                # coalesce(own_disc_id, disc_id)
    disc: int                    # disc_id: the record's current disc
    label_ids: frozenset[int]    # registered labels of its disc issues (unregistered ones left out)
    order_no: str | None         # SLUB "Bestellnummer"; None outside SLUB
    external_id: str


# SQL text the export of the rule lab (rebuild/lab/export.py) reads the same data with. The record is t;
# no parameters and no "%", so the text means the same with and without parameters.
_VIEW = "jsonb_array_elements_text(case when jsonb_typeof(t.payload -> 'view') = 'array' then t.payload -> 'view' else '[]'::jsonb end)"

ORDER_NO_SQL = f"""(select btrim(left(v.e, length(v.e) - length('{ORDER_SUFFIX}')))
    from {_VIEW} with ordinality v(e, n)
    where right(v.e, length('{ORDER_SUFFIX}')) = '{ORDER_SUFFIX}' order by v.n limit 1)"""

DNB_LINKS_FROM = """source_record t
  cross join lateral jsonb_array_elements(case when jsonb_typeof(t.payload -> 'df') = 'array'
                                               then t.payload -> 'df' else '[]'::jsonb end) f
  cross join lateral jsonb_array_elements(case when jsonb_typeof(f -> 3) = 'array'
                                               then f -> 3 else '[]'::jsonb end) sub"""
DNB_LINKS_WHERE = """t.source_id = (select id from source where code = 'dnb')
    and f ->> 0 = '777' and sub ->> 0 = 'w' and (sub ->> 1) ~ '^\\(DE-101\\)'"""
DNB_TARGET_SQL = "substring(sub ->> 1 from '^\\(DE-101\\)(.*)$')"      # the other side's external id

SLUB_SHELFMARKS_FROM = f"""source_record t
  cross join lateral {_VIEW} v
  cross join lateral regexp_split_to_table(v, ' & ') m
  cross join lateral (select regexp_replace(btrim(m), '\\s*\\([^()]*\\)$', '') shelfmark) x"""
SLUB_SHELFMARKS_WHERE = f"""t.source_id = (select id from source where code = 'slub')
    and starts_with(v, '{SHELFMARK_PREFIX}') and starts_with(shelfmark, '{SHELFMARK_PREFIX}')"""

SIDES_SQL = f"""
  select t.id, s.code source, coalesce(t.own_disc_id, t.disc_id) own_disc, t.disc_id disc, t.external_id,
         coalesce((select array_agg(distinct i.label_id) from record_issue i
                   where i.source_record_id = t.id and i.kind = 'disc' and i.label_id is not null), '{{}}') labels,
         case when s.code = 'slub' then {ORDER_NO_SQL} end order_no
  from source_record t join source s on s.id = t.source_id
  order by t.id
  limit %(limit)s"""

DNB_LINKS_SQL = f"""
  select l.id, o.id target_id
  from (select t.id, t.source_id, {DNB_TARGET_SQL} target from {DNB_LINKS_FROM} where {DNB_LINKS_WHERE}) l
  left join source_record o on o.source_id = l.source_id and o.external_id = l.target"""

SLUB_SHELFMARKS_SQL = f"select distinct t.id, shelfmark from {SLUB_SHELFMARKS_FROM} where {SLUB_SHELFMARKS_WHERE}"


class MergeRows(Protocol):
    """What the merge reads, as dicts: from the database (DatabaseRows) or from the files of the rule lab."""

    def sides(self) -> Iterable[dict]:
        """Every record, by id: id, source, own_disc, disc, external_id, labels, order_no."""

    def dnb_links(self) -> Iterable[dict]:
        """id, target_id (None: the target is no DNB record)."""

    def shelfmarks(self) -> Iterable[dict]:
        """id, shelfmark."""

    def keys(self) -> Iterable[dict]:
        """id, disc_key of the certain disc issues."""

    def mentions(self, ids: list[int]) -> Iterable[dict]:
        """The mentions of these records, by mention id: id (record), recording_id, matrix_key, title, side."""

    def decisions(self) -> Iterable[dict]:
        """Hand decisions between two records: a, b, status, same_source."""


@dataclass(frozen=True)
class DatabaseRows:
    conn: object
    limit: int | None = None      # only the first records by id

    def sides(self) -> Iterable[dict]:
        return self.conn.execute(SIDES_SQL, {"limit": self.limit})

    def dnb_links(self) -> Iterable[dict]:
        return self.conn.execute(DNB_LINKS_SQL)

    def shelfmarks(self) -> Iterable[dict]:
        return self.conn.execute(SLUB_SHELFMARKS_SQL)

    def keys(self) -> Iterable[dict]:
        return self.conn.execute(KEYS_SQL)

    def mentions(self, ids: list[int]) -> Iterable[dict]:
        return self.conn.execute(MENTIONS_SQL, (ids,))

    def decisions(self) -> Iterable[dict]:
        return self.conn.execute(DECISIONS_SQL)


def _sides(rows: MergeRows) -> dict[int, Side]:
    return {r["id"]: Side(r["id"], r["source"], r["own_disc"], r["disc"], frozenset(r["labels"]),
                          r["order_no"], r["external_id"]) for r in rows.sides()}


def _links(rows: MergeRows, sides: Mapping[int, Side]) -> tuple[set[tuple[int, int]], int]:
    pairs: set[tuple[int, int]] = set()
    missing = 0
    for r in rows.dnb_links():
        if r["target_id"] is None:
            if r["id"] in sides:
                missing += 1
        elif r["id"] != r["target_id"] and r["id"] in sides and r["target_id"] in sides:
            pairs.add((min(r["id"], r["target_id"]), max(r["id"], r["target_id"])))
    by_shelfmark: dict[str, set[int]] = defaultdict(set)
    for r in rows.shelfmarks():
        if r["id"] in sides:
            by_shelfmark[r["shelfmark"]].add(r["id"])
    for ids in by_shelfmark.values():
        pairs.update(combinations(sorted(ids), 2))
    log.info("%d side links, %d DNB links to missing records", len(pairs), missing)
    return pairs, missing


def load_sides(conn, limit: int | None = None) -> dict[int, Side]:
    """All records of all sources by id, withdrawn ones included; limit: only the first N by id."""
    return _sides(DatabaseRows(conn, limit))


def load_links(conn, sides: dict[int, Side]) -> tuple[set[tuple[int, int]], int]:
    """Undirected side links (a, b) with a < b, both in sides; and the DNB links whose target is no DNB record."""
    return _links(DatabaseRows(conn), sides)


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
    """Decide which records become one disc: pairs of the same source, linked or confirmed.

    A confirmed pair joins only records that no link group holds (or that are each other's link
    partner), and it skips the label check; a confirmed pair that would bridge or extend a group
    is ignored and reported under 'decision'."""
    edges = [(a, b) for a, b in links if a in sides and b in sides and sides[a].source == sides[b].source]
    comps: list[tuple[tuple[int, ...], bool]] = [(c, False) for c in _components(sides, edges)]
    taken = {r: c for c, _ in comps for r in c}      # record -> its link group
    unmerged: dict[str, list[tuple[int, ...]]] = defaultdict(list)
    for pair in sorted(tuple(sorted(p)) for p in confirmed if len(p) == 2):
        a, b = pair
        if a not in sides or b not in sides or sides[a].source != sides[b].source:
            continue
        if taken.get(a) == pair and taken.get(b) == pair:     # a link pair, now confirmed by hand
            comps = [(c, c == pair or flag) for c, flag in comps]
        elif a in taken or b in taken:
            unmerged["decision"].append(pair)
        else:
            comps.append((pair, True))
            taken[a] = taken[b] = pair
    comps.sort(key=lambda c: c[0][0])
    merged: list[tuple[int, ...]] = []
    for comp, is_confirmed in comps:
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
            # Rule 2 (different registered labels) is DNB only; a hand confirmation overrides it.
            if sides[part[0]].source == "dnb" and not is_confirmed and a and b and not a & b:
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


# --- The job --------------------------------------------------------------------

DECISIONS_SQL = """
  select ra.id a, rb.id b, d.status, d.source_a = d.source_b same_source
  from disc_match_decision d
  join source_record ra on ra.source_id = d.source_a and ra.external_id = d.external_a
  join source_record rb on rb.source_id = d.source_b and rb.external_id = d.external_b
  where ra.id <> rb.id"""

# Disc keys (spec v2 "Keys of a unit"); no parameters, so '%' is literal.
KEYS_SQL = """
  select source_record_id id, coalesce(family, 'label:' || label_id) || '#' || catalog_body disc_key
  from record_issue
  where kind = 'disc' and not uncertain and catalog_body not like 'raw:%'
    and (family is not null or label_id is not null)"""

MENTIONS_SQL = """
  select m.source_record_id id, m.recording_id, rc.matrix_key, m.title, m.side
  from mention m
  join unnest(%s::bigint[]) x(id) on x.id = m.source_record_id
  left join recording rc on rc.id = m.recording_id
  order by m.id"""

MOVE_SQL = """
  update source_record r set disc_id = v.disc_id, own_disc_id = v.own_disc_id
  from unnest(%s::bigint[], %s::bigint[], %s::bigint[]) v(id, disc_id, own_disc_id)
  where r.id = v.id"""

# Own disc o of a record that is no record's disc_id points to the disc of the record owning o.
REDIRECTS_SET_SQL = """
  insert into disc_redirect (old_id, new_id)
  select distinct on (o) o, disc_id from (
    select coalesce(own_disc_id, disc_id) o, disc_id from source_record where disc_id is not null) x
  where o <> disc_id and not exists (select 1 from source_record y where y.disc_id = x.o)
  order by o, disc_id
  on conflict (old_id) do update set new_id = excluded.new_id, merged_at = now()
  where disc_redirect.new_id <> excluded.new_id"""

REDIRECTS_DELETE_SQL = """
  delete from disc_redirect where old_id in (select disc_id from source_record where disc_id is not null)"""


def _decisions(rows: Iterable[dict], same_source: bool) -> tuple[set[frozenset[int]], set[frozenset[int]]]:
    """(rejected, confirmed) record-id pairs of the hand decisions within one source or between two."""
    rejected: set[frozenset[int]] = set()
    confirmed: set[frozenset[int]] = set()
    for r in rows:
        if r["same_source"] == same_source:
            (rejected if r["status"] == "rejected" else confirmed).add(frozenset((r["a"], r["b"])))
    return rejected, confirmed


def side_identities(recording_id: int | None, matrix_key: str | None) -> frozenset[Identity]:
    """("r", recording id) and ("k", matrix key without its scope); no "k" identity for a raw
    (unparsed) key such as "decca|raw:SideABSWS551". Empty without a recording: the side is not
    comparable."""
    if recording_id is None:
        return frozenset()
    ids: set[Identity] = {("r", recording_id)}
    key = scope_free_key(matrix_key)
    if key is not None:
        ids.add(("k", key))
    return frozenset(ids)


def _units(rows: MergeRows, sides: Mapping[int, Side], grouping: Grouping,
           keep: Iterable[int] = ()) -> list[Unit]:
    """The stage-2 units, sorted by first record: one per stage-1 merged group, one per other record.

    Only units that share a disc key with another unit are built (no other unit can join), plus
    the units of the records in keep (records of hand-confirmed pairs). Keys and mentions are
    read set-based; the units are assembled in Python."""
    group_of = {r: g for g in grouping.merged for r in g}

    def unit(r: int) -> tuple[int, ...]:
        return group_of.get(r, (r,))

    keys: dict[tuple[int, ...], set[str]] = defaultdict(set)
    for row in rows.keys():
        if row["id"] in sides:
            keys[unit(row["id"])].add(row["disc_key"])
    holders = Counter(k for ks in keys.values() for k in ks)
    wanted = {g for g, ks in keys.items() if any(holders[k] > 1 for k in ks)}
    wanted.update(unit(r) for r in keep if r in sides)
    wanted_ids = sorted(r for g in wanted for r in g)
    mentions: dict[int, list[tuple[str | None, str | None, frozenset[Identity]]]] = defaultdict(list)
    for row in rows.mentions(wanted_ids):
        mentions[row["id"]].append(
            (row["side"], row["title"], side_identities(row["recording_id"], row["matrix_key"])))
    units = [Unit(g, frozenset(keys.get(g, ())),
                  sides=tuple(identities for r in g for _, _, identities in mentions[r]),
                  listed=tuple(side for r in g for side in sides_of(mentions[r])))
             for g in sorted(wanted, key=lambda g: g[0])]
    log.info("%d units with a shared disc key (%d disc keys, %d mentions)", len(units), len(holders),
             sum(len(u.sides) for u in units))
    return units


def sync_redirects(conn) -> tuple[int, int]:
    """Make disc_redirect match the discs of all records; commits. Returns (set, deleted).
    A full scan: the repair pass after the batches, not run per batch."""
    deleted = conn.execute(REDIRECTS_DELETE_SQL).rowcount
    set_ = conn.execute(REDIRECTS_SET_SQL).rowcount
    conn.commit()
    return set_, deleted


def _batch_redirects(conn, touched: list[int], wanted: dict[int, int]) -> tuple[int, int]:
    """Redirects of the touched discs for one batch, from the plan (no scan of source_record):
    wanted maps a touched own disc nobody uses to the disc of its owner. Does not commit."""
    deleted = conn.execute(
        "delete from disc_redirect where old_id = any(%s)"
        " and exists (select 1 from source_record where disc_id = old_id)", (touched,)).rowcount
    set_ = 0
    if wanted:
        set_ = conn.execute(
            "insert into disc_redirect (old_id, new_id) select * from unnest(%s::bigint[], %s::bigint[])"
            " on conflict (old_id) do update set new_id = excluded.new_id, merged_at = now()"
            " where disc_redirect.new_id <> excluded.new_id",
            (list(wanted), list(wanted.values()))).rowcount
    return set_, deleted


@dataclass(frozen=True)
class Plan:
    sides: dict[int, Side]
    grouping: Grouping                 # stage 1
    desired: dict[int, int]
    missing_target: int
    units: list[Unit]                  # stage 2
    copies: CopyGrouping               # unit indices into units
    groups: list[tuple[int, ...]]      # record ids per merged disc after both stages, by min id


def combine_groups(merged: Iterable[tuple[int, ...]], units: list[Unit],
                   copies: CopyGrouping) -> list[tuple[int, ...]]:
    """Stage-1 groups no stage-2 group holds, plus the records of each stage-2 group."""
    joined = [tuple(sorted(r for i in g for r in units[i].records)) for g in copies.merged]
    in_joined = {r for g in joined for r in g}
    return sorted([g for g in merged if g[0] not in in_joined] + joined, key=lambda g: g[0])


def plan(conn, limit: int | None = None) -> Plan:
    """Read the records, links, keys, sides and decisions and work out the desired disc of every record."""
    return plan_from(DatabaseRows(conn, limit))


def plan_from(rows: MergeRows) -> Plan:
    """The desired disc of every record, from the rows of the database or of the rule lab's files."""
    sides = _sides(rows)
    links, missing = _links(rows, sides)
    decisions = list(rows.decisions())
    rejected, confirmed = _decisions(decisions, same_source=True)
    grouping = group_sides(sides, links, rejected, confirmed)
    cross_rejected, cross_confirmed = _decisions(decisions, same_source=False)
    # A same-source confirmation between records of two stage-1 units (stage 1 ignores a bridging
    # one) joins those units in stage 2, as a cross-source one does.
    group_of = {r: g for g in grouping.merged for r in g}
    bridging = {p for p in confirmed if len({group_of.get(r, (r,)) for r in p}) == 2}
    stage2_confirmed = cross_confirmed | bridging
    units = _units(rows, sides, grouping, keep={r for pair in stage2_confirmed for r in pair})
    copies = group_copies(units, rejected | cross_rejected, stage2_confirmed)
    groups = combine_groups(grouping.merged, units, copies)
    return Plan(sides, grouping, assign_discs(sides, groups), missing, units, copies, groups)


# Order of the source ids (migration 002), so a mix reads 'dnb+discogs'; unknown codes go last.
SOURCE_ORDER = ("slub", "dnb", "bnf", "sbn", "discogs")


def _mix(sides: Mapping[int, Side], group: Iterable[int]) -> str:
    """The source codes of a group in source order, e.g. 'dnb+discogs'."""
    def order(code: str) -> tuple[int, str]:
        return (SOURCE_ORDER.index(code) if code in SOURCE_ORDER else len(SOURCE_ORDER), code)

    return "+".join(sorted({sides[r].source for r in group}, key=order))


def _dry_run_redirects(conn, p: Plan) -> tuple[int, int]:
    """Redirect changes a real run would make, computed from the plan."""
    discs = {r: p.desired[r] for r in p.sides}
    used = set(discs.values())
    wanted: dict[int, int] = {}
    for r, s in sorted(p.sides.items()):
        if s.own_disc != discs[r] and s.own_disc not in used:
            wanted.setdefault(s.own_disc, discs[r])
    current = {r["old_id"]: r["new_id"] for r in conn.execute("select old_id, new_id from disc_redirect")}
    set_ = sum(1 for old, new in wanted.items() if current.get(old) != new)
    deleted = sum(1 for old in current if old in used)
    return set_, deleted


def build(conn, dry_run: bool = False, limit: int | None = None, batch_size: int = 10_000,
          plan_: Plan | None = None) -> dict:
    """Merge the side records into discs; commits per batch. Returns counts.

    dry_run computes the same counts and writes nothing. A real run always ends with refresh_figures.
    """
    if limit is not None and not dry_run:
        # A limited read cuts groups: links to records beyond the limit are lost, so a real run would
        # merge or undo pairs wrongly.
        raise ValueError("limit needs dry_run: a limited run would merge groups cut at the limit")
    p = plan_ or plan(conn, limit)
    moves = []     # (record id, disc_id, own_disc_id)
    moved = returned = 0
    for r, s in sorted(p.sides.items()):
        want = p.desired[r]
        if want == s.disc:
            continue
        if want == s.own_disc:
            returned += 1
            moves.append((r, want, None))
        else:
            moved += 1
            moves.append((r, want, s.own_disc))
    counts: dict = {
        "records": len(p.sides), "records_moved": moved, "records_returned": returned,
        "merged_groups": dict(Counter(_mix(p.sides, g) for g in p.groups)),
        "unmerged": {k: len(v) for k, v in p.grouping.unmerged.items()},
        "copy_unmerged": {k: len(v) for k, v in p.copies.unmerged.items()},
        "missing_target": p.missing_target,
    }
    if dry_run:
        counts["redirects_set"], counts["redirects_deleted"] = _dry_run_redirects(conn, p)
        return counts
    progress = Progress("merge-discs", len(moves))
    set_total = deleted_total = 0
    current = {r: s.disc for r, s in p.sides.items()}        # disc per record as committed so far
    in_use = Counter(current.values())
    owner: dict[int, int] = {}                               # own disc -> record that owns it
    for r, s in sorted(p.sides.items()):
        owner.setdefault(s.own_disc, r)
    for start in range(0, len(moves), batch_size):
        chunk = moves[start:start + batch_size]
        conn.execute(MOVE_SQL, ([m[0] for m in chunk], [m[1] for m in chunk], [m[2] for m in chunk]))
        # The redirects of the touched discs go in the same transaction: every commit is consistent.
        for r, want, _ in chunk:
            in_use[current[r]] -= 1
            in_use[want] += 1
            current[r] = want
        touched = sorted({d for m in chunk for d in (m[1], p.sides[m[0]].disc, p.sides[m[0]].own_disc)})
        wanted = {d: current[owner[d]] for d in touched
                  if d in owner and not in_use[d] and current[owner[d]] != d}
        s_, d_ = _batch_redirects(conn, touched, wanted)
        conn.commit()
        set_total += s_
        deleted_total += d_
        progress.advance(len(chunk))
    log.info("%s", progress.line())
    # Repair pass (also after an interrupted run); counts only what the batches did not already write.
    s_, d_ = sync_redirects(conn)
    counts["redirects_set"], counts["redirects_deleted"] = set_total + s_, deleted_total + d_
    refresh_figures(conn)      # always: a crash before the refresh is repaired by the next run
    return counts


# --- Report ---------------------------------------------------------------------

def _cell(value) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def _details(conn, ids: Iterable[int]) -> dict[int, dict]:
    ids = list(ids)
    out = {r["id"]: dict(r) for r in conn.execute(
        "select r.id, s.code source, r.external_id, r.title, r.disc_id,"
        " (select string_agg(coalesce(label_raw, '') || ' ' || coalesce(catalog_raw, ''), '; ' order by position)"
        "  from record_issue where source_record_id = r.id and kind = 'disc') number,"
        " (select string_agg(distinct matrix_raw, '; ') from mention"
        "  where source_record_id = r.id and matrix_raw <> '') matrix,"
        " (select string_agg(v, '; ') from jsonb_array_elements_text(case when jsonb_typeof(r.payload -> 'view') = 'array'"
        "  then r.payload -> 'view' else '[]'::jsonb end) v where v like %s || '%%') shelfmark"
        " from source_record r join source s on s.id = r.source_id where r.id = any(%s)",
        (SHELFMARK_PREFIX, ids))}
    return out


def _rows(conn, groups: list[tuple[int, ...]]) -> list[str]:
    details = _details(conn, [r for g in groups for r in g])
    lines = []
    for g in groups:
        for r in g:
            d = details[r]
            lines.append(f"| {d['source']} {_cell(d['external_id'])} | {_cell(d['number'])} | {_cell(d['title'])} "
                         f"| {_cell(d['matrix'])} | {_cell(d['shelfmark'])} | {d['disc_id']} |")
        lines.append("| | | | | | |")
    return lines


TABLE_HEAD = ["| Record | Label / number | Title | Matrix | Shelfmark | Disc |", "|---|---|---|---|---|---:|"]


# Reference cases of the v2 spec, from the local DB (2026-12-05): case -> (source code, external id).
REFERENCE_RECORDS: dict[str, list[tuple[str, str]]] = {
    "DA 1488 HMV/Electrola/Gramophone: one disc": [
        ("dnb", "1132090482"), ("dnb", "380005972"), ("dnb", "380356880"), ("dnb", "1099921341"),
        ("bnf", "ark:/12148/cb378923048"), ("bnf", "ark:/12148/cb38341925w"), ("bnf", "ark:/12148/cb41255618x"),
        ("discogs", "2131807"), ("discogs", "8225606")],
    "DA 1488 copies keyed DAN|1488|: apart from DA 1488": [("discogs", "12540999"), ("discogs", "30396206")],
    "Odeon 165049 (scope-free key KI|1067|): one disc": [("bnf", "ark:/12148/cb37935508v"), ("discogs", "9427323")],
    "Decca F 43098 (raw keys, different): two discs": [("dnb", "381282988"), ("discogs", "10175939")],
    "Columbia |39750| (one_side): two discs": [("discogs", "6264081"), ("discogs", "14879859")],
    "Odeon O 4745 / Odeon 281175 / Parlophon R 2372: three discs": [
        ("dnb", "380670208"), ("dnb", "380615371"), ("dnb", "380821974")],
    "v1 SLUB 12366 -> 685": [("slub", "THHA36SM3XN3PAGUVQ2OLXMRLDMDDJLO"), ("slub", "3IO6QPFSEBROBUONIQBHYKT7ZTSZ7N3J")],
    "v1 SLUB 13216 stays": [("slub", "VK24XSTOMX5CTEM5GX2DJ37ZPQ5VMZAE")],
    "v1 SLUB 8017 -> 7233": [("slub", "LZRFCJZEFUYF345CVS5TIB4P6BRNCA7A"), ("slub", "K7MWOPZUWJ5BOILYJQRJPXPSXQWJ5BSW")],
    "v1 SLUB 9809 -> 9755": [("slub", "Q4MKHLRTII5JWNTYU3WNWYQQTVALE6GC"), ("slub", "PZ36RZX7USMJZYRM2YQRMQI7DJB4P3FT")],
}

# Records shown per example group in the stage-2 tables (a key_too_large group can hold hundreds).
EXAMPLE_UNITS = 10


def _reference_rows(conn, desired: Mapping[int, int] | None) -> list[str]:
    wanted = [pair for pairs in REFERENCE_RECORDS.values() for pair in pairs]
    found = {(r["source"], r["external_id"]): r for r in conn.execute(
        "select r.id, s.code source, r.external_id, r.disc_id from source_record r join source s on s.id = r.source_id"
        " join unnest(%s::text[], %s::text[]) x(code, ext) on x.code = s.code and x.ext = r.external_id",
        ([p[0] for p in wanted], [p[1] for p in wanted]))}
    lines = ["| Case | Records (source external id: disc now -> planned) | Planned discs |", "|---|---|---:|"]
    for case, pairs in REFERENCE_RECORDS.items():
        cells, planned = [], set()
        for pair in pairs:
            r = found.get(pair)
            if r is None:
                cells.append(f"{pair[0]} {pair[1]}: missing")
                continue
            plan_disc = desired.get(r["id"], r["disc_id"]) if desired is not None else r["disc_id"]
            planned.add(plan_disc)
            cells.append(f"{pair[0]} {pair[1]}: {r['disc_id']} -> {plan_disc}")
        lines.append(f"| {_cell(case)} | {_cell('; '.join(cells))} | {len(planned)} |")
    return lines


def _copy_sample(conn, sides: dict[int, Side], units: list[Unit], copies: CopyGrouping,
                 per_mix: int) -> list[str]:
    """A seeded sample of the stage-2 merged discs, up to per_mix per source mix."""
    by_mix: dict[str, list[tuple[int, ...]]] = defaultdict(list)
    for g in copies.merged:
        by_mix[_mix(sides, (r for i in g for r in units[i].records))].append(g)
    rng = random.Random(1)
    out = ["", f"## Sample of merged discs across copies (up to {per_mix} per source mix)"]
    for mix, groups in sorted(by_mix.items()):
        sample = sorted(rng.sample(groups, min(per_mix, len(groups))))
        out += ["", f"### {mix} ({len(sample)} of {len(groups):,})", ""] + TABLE_HEAD
        out += _rows(conn, [tuple(r for i in g[:EXAMPLE_UNITS] for r in units[i].records) for g in sample])
    return out if by_mix else out + ["", "None."]


def report(conn, counts: dict, grouping: Grouping, sides: dict[int, Side], examples: int = 20, *,
           units: list[Unit] | None = None, copies: CopyGrouping | None = None,
           desired: Mapping[int, int] | None = None) -> str:
    """Counts, merged discs per source, unmerged groups by reason with examples, a seeded sample;
    with units and copies also the stage-2 sections and the reference cases (Markdown)."""
    out = ["# Disc merge", "", "| Count | Value |", "|---|---:|"]
    for key in ("records", "records_moved", "records_returned", "missing_target", "redirects_set",
                "redirects_deleted"):
        out.append(f"| {key} | {counts.get(key, 0):,} |")
    out += ["", "## Merged discs per source (both stages)", "", "| Sources | Discs |", "|---|---:|"]
    out += [f"| {source} | {n:,} |" for source, n in sorted(counts["merged_groups"].items())] or ["| none | 0 |"]
    out += ["", "## Not merged, by reason", "", "| Reason | Groups |", "|---|---:|"]
    out += [f"| {reason} | {len(groups):,} |" for reason, groups in sorted(grouping.unmerged.items())] \
        or ["| none | 0 |"]
    for reason, groups in sorted(grouping.unmerged.items()):
        out += ["", f"### {reason} (first {min(examples, len(groups))} of {len(groups):,})", ""] + TABLE_HEAD
        out += _rows(conn, groups[:examples])
    sample = random.Random(1).sample(grouping.merged, min(examples, len(grouping.merged)))
    out += ["", f"## Sample of merged discs ({len(sample)} of {len(grouping.merged):,})", ""] + TABLE_HEAD
    out += _rows(conn, sorted(sample))
    if units is not None and copies is not None:
        def records(group: tuple[int, ...]) -> tuple[int, ...]:
            return tuple(r for i in group[:EXAMPLE_UNITS] for r in units[i].records)

        mixes = Counter(_mix(sides, (r for i in g for r in units[i].records)) for g in copies.merged)
        out += ["", "## Merged across copies and sources", "", f"{len(units):,} units share a disc key.", "",
                "| Sources | Discs |", "|---|---:|"]
        out += [f"| {mix} | {n:,} |" for mix, n in sorted(mixes.items())] or ["| none | 0 |"]
        out += ["", "## Joined pairs, by method", "",
                "A joined pair still stays apart when its group is blocked (several_numbers, contradiction, decision).",
                "", "| Method | Pairs |", "|---|---:|"]
        out += [f"| {method} | {n:,} |" for method, n in sorted(Counter(copies.joined.values()).items())] \
            or ["| none | 0 |"]
        out += ["", "## Not merged across copies, by reason", "",
                "Pairs of units sharing a disc key; several_numbers, contradiction, key_too_large and decision"
                " can also be groups.", "", "| Reason | Pairs or groups |", "|---|---:|"]
        out += [f"| {reason} | {len(groups):,} |" for reason, groups in sorted(copies.unmerged.items())] \
            or ["| none | 0 |"]
        for reason, groups in sorted(copies.unmerged.items()):
            out += ["", f"### {reason} (first {min(examples, len(groups))} of {len(groups):,})", ""] + TABLE_HEAD
            out += _rows(conn, [records(g) for g in groups[:examples]])
        out += _copy_sample(conn, sides, units, copies, examples)
        doubtful = doubtful_joins(units, copies.merged)
        out += ["", "## Joins to check by hand", "",
                "Merged groups with a rule join where at least one side agrees only on a matrix key"
                " holding the disc's catalogue number (number_in_matrix) or only on raw-keyed recordings"
                " (raw_only; raw_or_number for both): such a join may rest on one side only.", "",
                "| Reason | Discs |", "|---|---:|"]
        out += [f"| {reason} | {len(groups):,} |" for reason, groups in sorted(doubtful.items())] or ["| none | 0 |"]
        for reason, groups in sorted(doubtful.items()):
            out += ["", f"### {reason} (first {min(examples, len(groups))} of {len(groups):,})", ""] + TABLE_HEAD
            out += _rows(conn, [records(g) for g in groups[:examples]])
        out += ["", "## Reference cases", ""] + _reference_rows(conn, desired)
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m catalogue.disc_merge")
    parser.add_argument("--dry-run", action="store_true", help="compute and report, write nothing")
    parser.add_argument("--limit", type=int, help="only the first N records by id (runtime estimate)")
    parser.add_argument("--batch-size", type=int, default=10_000)
    args = parser.parse_args(argv)
    if args.limit is not None and not args.dry_run:
        parser.error("--limit needs --dry-run (a limited run would merge groups cut at the limit)")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # A dry run holds the lock too: it reads a consistent state and no import changes the records meanwhile.
    with connect() as conn, pipeline_lock(conn):
        p = plan(conn, args.limit)
        counts = build(conn, args.dry_run, args.limit, args.batch_size, plan_=p)
        log.info("%s", counts)
        print(report(conn, counts, p.grouping, p.sides, units=p.units, copies=p.copies, desired=p.desired))


if __name__ == "__main__":
    main()

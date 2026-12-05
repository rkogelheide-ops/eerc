"""Disc merge: group the two sides of one physical disc under one disc.

docs/superpowers/specs/2026-12-05-disc-merge-design.md, "Findings in the raw data" and
"Side links (the rule)".

DNB and SLUB catalogue each side of a disc as its own record. A side link joins two such
records of the same source:

    DNB    MARC 777 "Erscheint mit", subfield w "(DE-101)<external_id>", names the other side
           (counted in both directions, also when the other record has no 777 back)
    SLUB   two records share a shelfmark: the payload.view entry starting "Fon-SNP-", split
           on " & ", trimmed, a trailing " (...)" such as " (Signatur)" removed (a range "Fon-SNP-A 246 - Fon-SNP-A 261" is one value)

This module reads the records (load_sides) and the links between them (load_links). Withdrawn
records are included, so the discs stay stable. A record's own disc is
coalesce(own_disc_id, disc_id). The links are extracted in SQL; the pairs are built in Python.

build() puts the records of a merged group on one disc (assign_discs) and keeps the disc the
record had before any merge in own_disc_id, so a hand rejection or a changed rule moves it back.
Old disc ids of merged-away discs resolve through disc_redirect (sync_redirects). Discs are
never deleted. The job is rerunnable: it writes only records whose disc changes, in batches
with one commit each.

Hand decisions: disc_match_decision rows of two records of the same source ('rejected' keeps
a group apart, 'confirmed' joins two records without a link).

Usage: python -m catalogue.disc_merge [--dry-run] [--limit N] [--batch-size N]
(job `merge-discs`; uses CATALOGUE_DATABASE_URL; prints the report)
"""

import logging
import random
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import combinations

from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.progress import Progress

log = logging.getLogger("catalogue.disc_merge")

SHELFMARK_PREFIX = "Fon-SNP-"
ORDER_SUFFIX = " (Bestellnummer)"


@dataclass(frozen=True)
class Side:
    record_id: int
    source: str                  # 'dnb' or 'slub'
    own_disc: int                # coalesce(own_disc_id, disc_id)
    disc: int                    # disc_id: the record's current disc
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
  select distinct r.id, shelfmark
  from source_record r
  cross join lateral jsonb_array_elements_text(case when jsonb_typeof(r.payload -> 'view') = 'array'
                                                    then r.payload -> 'view' else '[]'::jsonb end) v
  cross join lateral regexp_split_to_table(v, ' & ') m
  cross join lateral (select regexp_replace(btrim(m), '\\s*\\([^()]*\\)$', '') shelfmark) x
  where r.source_id = (select id from source where code = 'slub')
    and v like %(prefix)s || '%%' and shelfmark like %(prefix)s || '%%'"""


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
  select ra.id a, rb.id b, d.status
  from disc_match_decision d
  join source_record ra on ra.source_id = d.source_a and ra.external_id = d.external_a
  join source_record rb on rb.source_id = d.source_b and rb.external_id = d.external_b
  where d.source_a = d.source_b and ra.id <> rb.id"""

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


def load_decisions(conn) -> tuple[set[frozenset[int]], set[frozenset[int]]]:
    """(rejected, confirmed) record-id pairs of hand decisions between two records of one source."""
    rejected: set[frozenset[int]] = set()
    confirmed: set[frozenset[int]] = set()
    for r in conn.execute(DECISIONS_SQL):
        (rejected if r["status"] == "rejected" else confirmed).add(frozenset((r["a"], r["b"])))
    return rejected, confirmed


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
    grouping: Grouping
    desired: dict[int, int]
    missing_target: int


def plan(conn, limit: int | None = None) -> Plan:
    """Read the records, links and decisions and work out the desired disc of every record."""
    sides = load_sides(conn, limit)
    links, missing = load_links(conn, sides)
    rejected, confirmed = load_decisions(conn)
    grouping = group_sides(sides, links, rejected, confirmed)
    return Plan(sides, grouping, assign_discs(sides, grouping.merged), missing)


def _dry_run_redirects(conn, p: Plan) -> tuple[int, int]:
    """Redirect changes a real run would make, computed from the plan (sides of DNB and SLUB only)."""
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
        "merged_groups": dict(Counter(p.sides[g[0]].source for g in p.grouping.merged)),
        "unmerged": {k: len(v) for k, v in p.grouping.unmerged.items()},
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


def report(conn, counts: dict, grouping: Grouping, sides: dict[int, Side], examples: int = 20) -> str:
    """Counts, merged discs per source, unmerged groups by reason with examples, a seeded sample (Markdown)."""
    out = ["# Disc merge", "", "| Count | Value |", "|---|---:|"]
    for key in ("records", "records_moved", "records_returned", "missing_target", "redirects_set",
                "redirects_deleted"):
        out.append(f"| {key} | {counts.get(key, 0):,} |")
    out += ["", "## Merged discs per source", "", "| Source | Discs |", "|---|---:|"]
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
        print(report(conn, counts, p.grouping, p.sides))


if __name__ == "__main__":
    main()

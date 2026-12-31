"""One work per recording and disc side: the pass over the catalogue (issues #365 and #381, build step B5d).

The rule is catalogue.works.recording_rule, applied to groups: the entries connected by a confirmed
recording or by a side of a joined disc (mention_disc_side, build step B5b). A moved entry gets a link with
method 'recording' when the entry that names the same piece is on its own recording, else 'disc_side'. The
link it had before stays as 'rejected', so the original decision can be traced and a later run starts from it
again (ORIGINAL_LINKS). A local work whose entries all move redirects to the work that took most of them.

Usage: python -m catalogue.works.recording_works --dry-run [--sample N] [--review FILE]
       (uses CATALOGUE_DATABASE_URL)
"""

import argparse
import csv
import logging
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from catalogue.db import connect
from catalogue.disc_merge import _components
from catalogue.disc_side_links import METHOD as SIDE_METHOD
from catalogue.disc_side_links import write_sides
from catalogue.progress import Progress
from catalogue.works.index import RESOLVED
from catalogue.works.matching import MAX_DEPTH
from catalogue.works.recording_rule import Entry, Held, Move, Work, decide, split
from catalogue.works.sides import side_credits
from catalogue.works.signals import Signals, work_signals

log = logging.getLogger(__name__)

METHOD = "recording"
WEAK_METHOD = "recording_weak"   # the target's own links in the group are all title_only or parent_only
WEAK_SIDE_METHOD = "disc_side_weak"
MOVED_METHODS = (METHOD, WEAK_METHOD, SIDE_METHOD, WEAK_SIDE_METHOD)
_MOVED = str(MOVED_METHODS)
CONFIDENCE = 0.5
BUILD_VERSION = "recording-1"
CHUNK = 5_000              # groups per batch

# The work links as they were before the moves (a relation with mention_work's columns): the rejected
# link of a moved entry counts, its link made here (MOVED_METHODS) does not, nor do links rejected by hand.
# A moved link shares its segment with the one before it, which tells that one from a hand decision.
ORIGINAL_LINKS = f"""(select o.* from mention_work o where o.method not in {_MOVED} and (o.status <> 'rejected'
  or o.work_id = (select x.work_id from mention_work x join mention_work r on r.mention_id = x.mention_id
                  and r.method in {_MOVED} and r.segment is not distinct from x.segment
                  where x.mention_id = o.mention_id and x.status = 'rejected' and x.method not in {_MOVED}
                  order by x.work_id limit 1)))"""


class WorkCatalogue:
    """The works as the rule reads them, fetched once each."""

    def __init__(self, parents: Iterable[dict], fetch: Callable[[list[int]], Iterable[dict]]):
        """parents: child, parent (the first parent of a work counts). fetch: the rows of these works with id,
        title, composer_key, origin, catalogue_no, work_type and links (its entries in the catalogue)."""
        self.fetch = fetch
        self.rows: dict[int, dict] = {}
        self.works: dict[int, Work] = {}
        self.parents: dict[int, int] = {}
        for r in parents:
            if r["child"] != r["parent"]:
                self.parents.setdefault(r["child"], r["parent"])

    def _ancestors(self, work_id: int) -> tuple[int, ...]:
        found: list[int] = []
        while len(found) < MAX_DEPTH:
            work_id = self.parents.get(work_id)
            if work_id is None or work_id in found:
                break
            found.append(work_id)
        return tuple(found)

    def _signals(self, work_id: int) -> Signals:
        r = self.rows[work_id]
        return work_signals([r["title"]], r["catalogue_no"], r["work_type"])

    def of(self, ids: set[int]) -> dict[int, Work]:
        new = ids - self.works.keys()
        ancestors = {i: self._ancestors(i) for i in new}
        wanted = (new | {a for found in ancestors.values() for a in found}) - self.rows.keys()
        for r in self.fetch(sorted(wanted)):
            self.rows[r["id"]] = r
        for i in new:
            r, signals = self.rows[i], self._signals(i)
            for a in ancestors[i]:
                signals = signals.merged(self._signals(a))
            self.works[i] = Work(i, r["title"], r["composer_key"], r["origin"] != "local", r["links"],
                                 ancestors[i], signals)
        return {i: self.works[i] for i in ids}


def group_ids(pairs: Iterable[tuple[int, int]]) -> dict[int, int]:
    """The groups that (recording, side) pairs connect. A recording is the negative of its id, a side its id;
    the group is named after its lowest member."""
    edges = [(-recording, side) for recording, side in pairs]
    return {node: group[0] for group in _components({x for edge in edges for x in edge}, edges) for node in group}


class Decided(NamedTuple):
    """The decision for one group of entries."""
    moves: list[tuple[Move, str]]       # with the method of the new link
    held: list[Held]
    split_before: bool                  # alike titles on different works, before and after the moves
    split_after: bool


def decide_group(rows: Sequence[dict], composers: Mapping[int, Collection[str]], rejected: Mapping[int, set[int]],
                 works: Mapping[int, Work]) -> Decided:
    """Apply the rule to the entries of one group. rows: mention_id, recording_id, title, segment, work_id,
    method, confidence, eligible; the recording is null unless the entry is confirmed there. composers: mention -> the composer keys of its authoring credits;
    rejected: mention -> works with a rejected link."""
    entries = [Entry(r["mention_id"], r["title"], r["segment"] or r["title"], r["work_id"], r["method"],
                     float(r["confidence"] or 0), frozenset(composers.get(r["mention_id"], ())),
                     frozenset(rejected.get(r["mention_id"], set()) - {r["work_id"]})) for r in rows]
    moves, held = decide([x for x, r in zip(entries, rows) if r["eligible"]], works)
    recording = {r["mention_id"]: r["recording_id"] for r in rows}

    def method(move: Move) -> str:
        own = recording[move.mention_id]
        if own is not None and own == recording[move.evidence_mention]:
            return WEAK_METHOD if move.weak else METHOD
        return WEAK_SIDE_METHOD if move.weak else SIDE_METHOD

    return Decided([(m, method(m)) for m in moves], held,
                   split(entries, {}), split(entries, {m.mention_id: m.to_work for m in moves}))


def _work_catalogue(conn) -> WorkCatalogue:
    parents = conn.execute(
        f"select {RESOLVED.format('from_work_id')} child, {RESOLVED.format('to_work_id')} parent"
        " from work_relation where type = 'part_of' order by from_work_id, to_work_id")
    return WorkCatalogue(parents, lambda ids: conn.execute(
        "select w.id, w.title, w.composer_key, w.origin, w.catalogue_no, w.work_type, coalesce(t.n, 0) links"
        " from work w left join _rw_total t on t.work_id = w.id where w.id = any(%s)", (ids,)))


def _load(conn, recording_ids: set[int] | None) -> dict[str, int]:
    """The temp tables of a run: _rw_total (entries per work), _rw_link (the entries with one work that are
    confirmed on a recording or share a disc side, with their group) and _rw_group (the groups to decide,
    numbered)."""
    conn.execute("drop table if exists _rw_total, _rw_link, _rw_node, _rw_group, _rw_move")
    conn.execute(f"create temp table _rw_original on commit drop as select * from {ORIGINAL_LINKS} o")
    conn.execute("create temp table _rw_total on commit drop as"
                 " select work_id, count(*)::int n from _rw_original group by work_id")
    conn.execute("alter table _rw_total add primary key (work_id)")
    conn.execute(
        "create temp table _rw_link on commit drop as select * from ("
        " select case when m.link_status = 'confirmed' then m.recording_id end recording_id, o.side_id,"
        "   m.id mention_id, m.title, l.work_id, l.method, l.confidence, l.segment,"
        "   not l.side_uncertain and l.title_kind is distinct from 'contained_in' eligible,"
        "   count(*) over (partition by m.id) works, null::bigint group_id"
        " from _rw_original l join mention m on m.id = l.mention_id"
        " left join mention_disc_side o on o.mention_id = m.id"
        " where o.side_id is not null or (m.recording_id is not null and m.link_status = 'confirmed')) x"
        " where works = 1 and title is not null and position(' / ' in title) = 0")
    conn.execute("drop table _rw_original")
    groups = group_ids((r["recording_id"], r["side_id"]) for r in conn.execute(
        "select distinct recording_id, side_id from _rw_link where recording_id is not null and side_id is not null"))
    conn.execute("create temp table _rw_node (node bigint primary key, group_id bigint not null) on commit drop")
    with conn.cursor().copy("copy _rw_node from stdin") as copy:
        for row in groups.items():
            copy.write_row(row)
    conn.execute("analyze _rw_node")
    # a recording or side without a partner is a group of its own
    conn.execute("update _rw_link set group_id = coalesce("
                 "(select n.group_id from _rw_node n where n.node = coalesce(side_id, -recording_id)),"
                 " side_id, -recording_id)")
    conn.execute("create index on _rw_link (group_id)")
    conn.execute("create temp table _rw_group on commit drop as"
                 " select row_number() over (order by group_id) n, group_id from _rw_link"
                 " group by group_id having count(distinct work_id) > 1"
                 "   and (%s or bool_or(recording_id = any(%s)))",
                 (recording_ids is None, sorted(recording_ids or ())))
    conn.execute("alter table _rw_group add primary key (n)")
    conn.execute("analyze _rw_link")
    conn.execute("create temp table _rw_move (mention_id bigint primary key, from_work bigint not null,"
                 " to_work bigint not null, how text not null, evidence_mention bigint not null,"
                 " method text not null) on commit drop")
    return conn.execute(
        "select (select count(*) from _rw_group) groups, (select count(*) from"
        " (select 1 from _rw_link group by group_id having count(*) > 1) c) comparable").fetchone()


def _decide(conn, total: int) -> Counter:
    """Fill _rw_move; -> the counts of the decisions."""
    counts: Counter = Counter()
    works = _work_catalogue(conn)
    progress = Progress("B5d works per recording and side", total, logger=log)
    for start in range(1, total + 1, CHUNK):
        rows = conn.execute("select l.* from _rw_group g join _rw_link l on l.group_id = g.group_id"
                            " where g.n between %s and %s order by g.n, l.mention_id",
                            (start, start + CHUNK - 1)).fetchall()
        ids = [r["mention_id"] for r in rows]
        credits = side_credits(conn, ids)
        rejected: dict[int, set[int]] = defaultdict(set)
        for r in conn.execute("select mention_id, work_id from mention_work"
                              " where mention_id = any(%s) and status = 'rejected'", (ids,)):
            rejected[r["mention_id"]].add(r["work_id"])
        known = works.of({r["work_id"] for r in rows})
        composers = {mention: keys for mention, (keys, _, _) in credits.items()}
        groups: dict[int, list[dict]] = defaultdict(list)
        for r in rows:
            groups[r["group_id"]].append(r)
        with conn.cursor().copy("copy _rw_move from stdin") as copy:
            for found in groups.values():
                decided = decide_group(found, composers, rejected, known)
                for move, method in decided.moves:
                    copy.write_row((*move[:5], method))
                    counts[move.how] += 1
                    counts["by_side"] += method in (SIDE_METHOD, WEAK_SIDE_METHOD)
                counts["moves"] += len(decided.moves)
                counts.update(f"held_{h.reason}" for h in decided.held)
                counts["split_before"] += decided.split_before
                counts["split_after"] += decided.split_after
        progress.advance(len(groups))
    return counts


# The redirects of this step: local work -> the work that took most of its entries, if all of them moved.
_EMPTIED = """create temp table _rw_emptied on commit drop as
  select distinct on (from_work) from_work, to_work from (
    select m.from_work, m.to_work, count(*) n, sum(count(*)) over (partition by m.from_work) moved
    from _rw_move m join work w on w.id = m.from_work and w.origin = 'local' group by 1, 2) x
  join _rw_total t on t.work_id = x.from_work and t.n = x.moved
  order by from_work, x.n desc, to_work"""
_NEW = (" from _rw_move v join mention_work o on o.mention_id = v.mention_id and o.work_id = v.from_work"
        " where not exists (select 1 from mention_work r where r.mention_id = v.mention_id"
        f"   and r.work_id = v.to_work and r.method = v.method)")
_GONE = (f" from mention_work r where r.method in {_MOVED} and not exists"
         " (select 1 from _rw_move v where v.mention_id = r.mention_id and v.to_work = r.work_id"
         f" and r.method = v.method)")


def _write(conn) -> None:
    """Bring mention_work and work_redirect in line with _rw_move; only rows that differ are written."""
    conn.execute("create temp table _rw_undo on commit drop as select o.mention_id, o.work_id"
                 f" from {ORIGINAL_LINKS} o where o.status = 'rejected'"
                 " and not exists (select 1 from _rw_move v where v.mention_id = o.mention_id)")
    conn.execute("delete from mention_work d using (select r.mention_id, r.work_id" + _GONE + ") g"
                 " where d.mention_id = g.mention_id and d.work_id = g.work_id")
    conn.execute("update mention_work o set status = 'candidate' from _rw_undo u"
                 " where o.mention_id = u.mention_id and o.work_id = u.work_id")
    conn.execute("insert into mention_work (mention_id, work_id, status, method, confidence, segment, title_kind,"
                 " side_uncertain, build_version) select v.mention_id, v.to_work, 'candidate',"
                 f" v.method, %s, o.segment,"
                 " o.title_kind, false, %s" + _NEW, (CONFIDENCE, BUILD_VERSION))
    conn.execute("update mention_work o set status = 'rejected' from _rw_move v"
                 " where o.mention_id = v.mention_id and o.work_id = v.from_work and o.status <> 'rejected'")
    # only this step redirects local works
    conn.execute("delete from work_redirect rd using work w where w.id = rd.old_id and w.origin = 'local'"
                 " and not exists (select 1 from _rw_emptied e where (e.from_work, e.to_work) = (rd.old_id, rd.new_id))")
    conn.execute("insert into work_redirect (old_id, new_id) select from_work, to_work from _rw_emptied"
                 " on conflict (old_id) do nothing")


def unite_works(conn, recording_ids: set[int] | None = None, commit: bool = True,
                write: bool = True) -> dict[str, int | float]:
    """Decide the works of every recording and disc side again, from the links as they were before any move.

    Returns "groups": groups of entries, connected by recordings and sides, on at least two works, "moves"
    and its parts "title", "segment", "numbers", "by_side": moves whose evidence is only on the disc side,
    "held_composer", "held_ambiguous", "held_authority": entries that stay,
    "comparable": groups with at least two entries of one work each, "split_before" and
    "split_after": those with alike titles on different works, "emptied": local works without entries,
    "changed": links written or removed, and the seconds spent loading ("load_s") and deciding ("decide_s").
    Runs in the caller's transaction; commits at the end unless commit is False. With write False nothing
    is written, "changed" counts what a run would write, and the decisions stay in the temp table _rw_move
    until the transaction ends. recording_ids limits a dry run to the groups that hold one of them.
    """
    if write and recording_ids is not None:
        raise ValueError("a scope is for dry runs only: writing needs every recording")
    started = time.monotonic()
    totals = _load(conn, recording_ids)
    loaded = time.monotonic()
    found = _decide(conn, totals["groups"])
    conn.execute("analyze _rw_move")
    conn.execute("drop table if exists _rw_emptied")
    conn.execute(_EMPTIED)
    keys = ("moves", "title", "segment", "numbers", "by_side", "held_composer", "held_ambiguous", "held_authority",
            "split_before", "split_after")
    changed = sum(conn.execute("select count(*) n" + rows).fetchone()["n"] for rows in (_NEW, _GONE))
    counts = {**totals, **{k: found[k] for k in keys},
              "emptied": conn.execute("select count(*) n from _rw_emptied").fetchone()["n"], "changed": changed,
              "load_s": round(loaded - started, 1), "decide_s": round(time.monotonic() - loaded, 1)}
    if write:
        _write(conn)
    if commit:
        conn.commit()
    return counts


# ------------------------------------------------------------------ dry run

REVIEW_ROWS = 100
REVIEW_PER_KIND = 40
REVIEW_COLUMNS = ("random", "how", "recording_id", "source", "external_id", "mention_id", "title", "credits",
                  "from_work", "from_title", "from_composer", "to_work", "to_title", "to_composer",
                  "evidence_source", "evidence_external_id", "evidence_title")


def pick_review(conn, seed: int) -> list[tuple[int, bool]]:
    """(mention, drawn at random from all): REVIEW_ROWS random moves of _rw_move, then further random
    ones until every kind of evidence has REVIEW_PER_KIND (or all it has). Fixed by the seed."""
    return [(r["mention_id"], r["random"]) for r in conn.execute(
        "select mention_id, place <= %(rows)s random from ("
        " select mention_id, place, row_number() over (partition by how order by place) nth from ("
        "  select mention_id, how, row_number() over (order by md5(mention_id || '/' || %(seed)s::text), mention_id)"
        "  place from _rw_move) a) b where place <= %(rows)s or nth <= %(kind)s order by place",
        {"rows": REVIEW_ROWS, "kind": REVIEW_PER_KIND, "seed": seed})]


def write_review(conn, path: Path, seed: int) -> int:
    """The review sample as CSV; returns the number of rows."""
    picked = dict(pick_review(conn, seed))
    rows = conn.execute(
        "select v.how, m.recording_id, s.code source, r.external_id, v.mention_id, m.title,"
        " (select string_agg(mp.name_as_credited || ' (' || coalesce(mp.role_category, '?') || ')', '; '"
        "    order by mp.position) from mention_person mp where mp.mention_id = m.id) credits,"
        " v.from_work, f.title from_title, f.composer_key from_composer,"
        " v.to_work, t.title to_title, t.composer_key to_composer,"
        " es.code evidence_source, er.external_id evidence_external_id, em.title evidence_title"
        " from _rw_move v join mention m on m.id = v.mention_id join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id join work f on f.id = v.from_work join work t on t.id = v.to_work"
        " join mention em on em.id = v.evidence_mention join source_record er on er.id = em.source_record_id"
        " join source es on es.id = er.source_id where v.mention_id = any(%s)", (list(picked),)).fetchall()
    place = {mention: n for n, mention in enumerate(picked)}
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, REVIEW_COLUMNS)
        writer.writeheader()
        writer.writerows({"random": int(picked[r["mention_id"]]), **r}
                         for r in sorted(rows, key=lambda r: place[r["mention_id"]]))
    return len(rows)


def _sample_recordings(conn, n: int, seed: int) -> set[int]:
    """n random recordings (fixed by the seed) whose confirmed entries are on at least two works."""
    return {r["recording_id"] for r in conn.execute(
        "select recording_id from (select m.recording_id from mention m join mention_work mw on mw.mention_id = m.id"
        " where m.recording_id is not null and m.link_status = 'confirmed' and mw.status <> 'rejected'"
        " group by 1 having count(distinct mw.work_id) > 1) x order by md5(recording_id || '/' || %s::text)"
        " limit %s", (seed, n))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m catalogue.works.recording_works",
                                     description="Dry run of one work per recording and side (#365, #381): decide, count, roll back.")
    parser.add_argument("--dry-run", action="store_true", help="required: nothing is written")
    parser.add_argument("--sample", type=int, help="limit the run to N random recordings with several works")
    parser.add_argument("--seed", type=int, default=365)
    parser.add_argument("--review", type=Path,
                        help=f"write {REVIEW_ROWS} random moves, and at least {REVIEW_PER_KIND} of each kind, to this CSV")
    args = parser.parse_args(argv)
    if not args.dry_run:
        print("Only --dry-run is supported; the links are written by the rebuild step B5d"
              " (rebuild/stage_b_side_works.py).", file=sys.stderr)
        return 2
    started = time.monotonic()
    with connect() as conn:
        try:
            if conn.execute("select to_regclass('mention_disc_side') is null missing").fetchone()["missing"]:
                # a build from before #381
                conn.execute("create temp table mention_disc_side (mention_id bigint primary key,"
                             " side_id bigint not null, how text not null) on commit drop")
                write_sides(conn)
                conn.execute("analyze mention_disc_side")
            scope = None if args.sample is None else _sample_recordings(conn, args.sample, args.seed)
            counts = unite_works(conn, scope, commit=False, write=False)
            print(" ".join(f"{k} {v}" for k, v in counts.items()))
            if args.review:
                print(f"review sample: {write_review(conn, args.review, args.seed)} rows in {args.review}")
            print(f"wall time {time.monotonic() - started:.1f} s")
        finally:
            conn.rollback()
    return 0


if __name__ == "__main__":
    sys.exit(main())

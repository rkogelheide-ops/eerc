"""One work per recording: the pass over the catalogue (issue #365, build step B4b).

The rule is catalogue.works.recording_rule. A moved entry gets a link with method 'recording'; the link
it had before stays as 'rejected', so the original decision can be traced and a later run starts from it
again (ORIGINAL_LINKS). A local work whose entries all move redirects to the work that took most of them.

Usage: python -m catalogue.works.recording_works --dry-run (uses CATALOGUE_DATABASE_URL)
"""

import logging
import time
from collections import Counter, defaultdict

from catalogue.progress import Progress
from catalogue.works.index import RESOLVED
from catalogue.works.matching import MAX_DEPTH
from catalogue.works.recording_rule import Entry, Work, decide, split
from catalogue.works.sides import side_credits
from catalogue.works.signals import Signals, work_signals

log = logging.getLogger(__name__)

METHOD = "recording"
CONFIDENCE = 0.5
BUILD_VERSION = "recording-1"
CHUNK = 5_000              # recordings per batch

# The work links as they were before the moves (a relation with mention_work's columns): the rejected
# link of a moved entry counts, its 'recording' link does not, and neither do links rejected by hand.
# A moved link shares its segment with the one before it, which tells that one from a hand decision.
ORIGINAL_LINKS = f"""(select o.* from mention_work o where o.method <> '{METHOD}' and (o.status <> 'rejected'
  or o.work_id = (select x.work_id from mention_work x join mention_work r on r.mention_id = x.mention_id
                  and r.method = '{METHOD}' and r.segment is not distinct from x.segment
                  where x.mention_id = o.mention_id and x.status = 'rejected' and x.method <> '{METHOD}'
                  order by x.work_id limit 1)))"""


class _Works:
    """The works of the recordings as the rule reads them, fetched once each."""

    def __init__(self, conn):
        self.conn = conn
        self.rows: dict[int, dict] = {}
        self.works: dict[int, Work] = {}
        self.parents: dict[int, int] = {}
        for r in conn.execute(f"select {RESOLVED.format('from_work_id')} child, {RESOLVED.format('to_work_id')} parent"
                              " from work_relation where type = 'part_of' order by from_work_id, to_work_id"):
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
        for r in self.conn.execute(
                "select w.id, w.title, w.composer_key, w.origin, w.catalogue_no, w.work_type, coalesce(t.n, 0) links"
                " from work w left join _rw_total t on t.work_id = w.id where w.id = any(%s)", (sorted(wanted),)):
            self.rows[r["id"]] = r
        for i in new:
            r, signals = self.rows[i], self._signals(i)
            for a in ancestors[i]:
                signals = signals.merged(self._signals(a))
            self.works[i] = Work(i, r["title"], r["composer_key"], r["origin"] != "local", r["links"],
                                 ancestors[i], signals)
        return {i: self.works[i] for i in ids}


def _load(conn, recording_ids: set[int] | None) -> dict[str, int]:
    """The temp tables of a run: _rw_total (entries per work), _rw_link (the confirmed entries with one
    work) and _rw_recording (the recordings to decide, numbered)."""
    conn.execute("drop table if exists _rw_total, _rw_link, _rw_recording, _rw_move")
    conn.execute(f"create temp table _rw_original on commit drop as select * from {ORIGINAL_LINKS} o")
    conn.execute("create temp table _rw_total on commit drop as"
                 " select work_id, count(*)::int n from _rw_original group by work_id")
    conn.execute("alter table _rw_total add primary key (work_id)")
    conn.execute(
        "create temp table _rw_link on commit drop as select * from ("
        " select m.recording_id, m.id mention_id, m.title, l.work_id, l.method, l.confidence, l.segment,"
        "   not l.side_uncertain and l.title_kind is distinct from 'contained_in' eligible,"
        "   count(*) over (partition by m.id) works"
        " from _rw_original l join mention m on m.id = l.mention_id"
        " where m.recording_id is not null and m.link_status = 'confirmed'"
        "   and (%(all)s or m.recording_id = any(%(ids)s))) x"
        " where works = 1 and title is not null and position(' / ' in title) = 0",
        {"all": recording_ids is None, "ids": sorted(recording_ids or ())})
    conn.execute("drop table _rw_original")
    conn.execute("create index on _rw_link (recording_id)")
    conn.execute("create temp table _rw_recording on commit drop as"
                 " select row_number() over (order by recording_id) n, recording_id from _rw_link"
                 " group by recording_id having count(distinct work_id) > 1")
    conn.execute("alter table _rw_recording add primary key (n)")
    conn.execute("analyze _rw_link")
    conn.execute("create temp table _rw_move (mention_id bigint primary key, from_work bigint not null,"
                 " to_work bigint not null, how text not null, evidence_mention bigint not null) on commit drop")
    return conn.execute(
        "select (select count(*) from _rw_recording) recordings, (select count(*) from"
        " (select 1 from _rw_link group by recording_id having count(*) > 1) c) comparable").fetchone()


def _decide(conn, total: int) -> Counter:
    """Fill _rw_move; -> the counts of the decisions."""
    counts: Counter = Counter()
    works = _Works(conn)
    progress = Progress("B4b works per recording", total, logger=log)
    for start in range(1, total + 1, CHUNK):
        rows = conn.execute("select l.* from _rw_recording r join _rw_link l on l.recording_id = r.recording_id"
                            " where r.n between %s and %s order by r.n, l.mention_id",
                            (start, start + CHUNK - 1)).fetchall()
        ids = [r["mention_id"] for r in rows]
        credits = side_credits(conn, ids)
        rejected: dict[int, set[int]] = defaultdict(set)
        for r in conn.execute("select mention_id, work_id from mention_work"
                              " where mention_id = any(%s) and status = 'rejected'", (ids,)):
            rejected[r["mention_id"]].add(r["work_id"])
        known = works.of({r["work_id"] for r in rows})
        recordings: dict[int, list[tuple[Entry, bool]]] = defaultdict(list)
        for r in rows:
            mention, work = r["mention_id"], r["work_id"]
            composers = credits[mention][0] if mention in credits else ()
            recordings[r["recording_id"]].append((Entry(
                mention, r["title"], r["segment"] or r["title"], work, r["method"], float(r["confidence"] or 0),
                frozenset(composers), frozenset(rejected.get(mention, set()) - {work})), r["eligible"]))
        with conn.cursor().copy("copy _rw_move from stdin") as copy:
            for found in recordings.values():
                moves, held = decide([x for x, eligible in found if eligible], known)
                for move in moves:
                    copy.write_row(move)
                    counts[move.how] += 1
                counts["moves"] += len(moves)
                counts.update(f"held_{h.reason}" for h in held)
                entries = [x for x, _ in found]
                counts["split_before"] += split(entries, {})
                counts["split_after"] += split(entries, {m.mention_id: m.to_work for m in moves})
        progress.advance(len(recordings))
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
        f"   and r.work_id = v.to_work and r.method = '{METHOD}')")
_GONE = (f" from mention_work r where r.method = '{METHOD}' and not exists"
         " (select 1 from _rw_move v where v.mention_id = r.mention_id and v.to_work = r.work_id)")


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
                 " side_uncertain, build_version) select v.mention_id, v.to_work, 'candidate', %s, %s, o.segment,"
                 " o.title_kind, false, %s" + _NEW, (METHOD, CONFIDENCE, BUILD_VERSION))
    conn.execute("update mention_work o set status = 'rejected' from _rw_move v"
                 " where o.mention_id = v.mention_id and o.work_id = v.from_work and o.status <> 'rejected'")
    # only this step redirects local works
    conn.execute("delete from work_redirect rd using work w where w.id = rd.old_id and w.origin = 'local'"
                 " and not exists (select 1 from _rw_emptied e where (e.from_work, e.to_work) = (rd.old_id, rd.new_id))")
    conn.execute("insert into work_redirect (old_id, new_id) select from_work, to_work from _rw_emptied"
                 " on conflict (old_id) do nothing")


def unite_works(conn, recording_ids: set[int] | None = None, commit: bool = True,
                write: bool = True) -> dict[str, int | float]:
    """Decide the work of every recording again, from the links as they were before any move.

    Returns "recordings": recordings with entries on at least two works, "moves" and its parts "title",
    "segment", "numbers", "held_composer", "held_ambiguous", "held_authority": entries that stay,
    "comparable": recordings with at least two entries of one work each, "split_before" and
    "split_after": those with alike titles on different works, "emptied": local works without entries,
    "changed": links written or removed, and the seconds spent loading ("load_s") and deciding ("decide_s").
    Runs in the caller's transaction; commits at the end unless commit is False. With write False nothing
    is written, "changed" counts what a run would write, and the decisions stay in the temp table _rw_move
    until the transaction ends. recording_ids limits a dry run.
    """
    if write and recording_ids is not None:
        raise ValueError("a scope is for dry runs only: writing needs every recording")
    started = time.monotonic()
    totals = _load(conn, recording_ids)
    loaded = time.monotonic()
    found = _decide(conn, totals["recordings"])
    conn.execute("analyze _rw_move")
    conn.execute("drop table if exists _rw_emptied")
    conn.execute(_EMPTIED)
    keys = ("moves", "title", "segment", "numbers", "held_composer", "held_ambiguous", "held_authority",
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

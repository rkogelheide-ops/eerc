"""Split stored Discogs records into one mention per side without a new harvest (#77).

Records imported before the side split hold one mention for the whole release (no side, the
release title, the release credits). This job derives every stored, non-withdrawn Discogs
record again with the current `discogs.derive()` and compares the result with the stored
mentions on (matrix_raw, side, side_uncertain, title, matrix_variants, credits). Only records
that differ are rewritten, the way an import rewrites a changed record: their mentions are
deleted and the derived ones inserted, and the touched recordings are linked again. A repeat
run finds nothing to do; a stopped run resumes.

Deleting a mention removes its work links by cascade, so before that the job notes the local
works the record's mentions were linked to and their unmatched keys in work_recheck, which
build-works reads (design "Works and recordings whose sides are rewritten").

Public recording IDs keep resolving: a recording that held a deleted mention and now holds none
(neither recording_id nor own_recording_id) is redirected to its successor, the one recording of
the record's new mentions whose matrix_raw or matrix_variants hold a raw value that pointed at it
(e.g. an unparsed value that is now a variant of the side's parsable value), with renormalize's
merge. One without a single successor stays as it is and is counted as emptied.

Work decisions are keyed by matrix_raw: one on a record whose sides all have matrix_raw = ''
would apply to every side, so the job stops if such a decision exists.

Withdrawn records are skipped: a record revived later keeps its old shape until the job runs again.

Usage: python -m catalogue.rederive_sides [--batch-size N] [--limit N] [--dry-run]
  (uses CATALOGUE_DATABASE_URL). --dry-run rolls every batch back (runtime estimate);
  --limit reads only the first N records by id and also prints the emptied recordings (left
  without mentions and without a single successor) extrapolated to all non-withdrawn Discogs
  records (the value the warning checks); the count of emptied recordings in a dry run is a lower bound, since each batch is rolled back and
  later batches do not see earlier ones.
  A real run ends like an import: persons from
  new authority hints, credits linked, roles backfilled, links by name, figures.
"""

import argparse
import logging
import time
from collections import defaultdict
from dataclasses import dataclass

from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.importers import discogs
from catalogue.importers.flow import (_get_recordings, _insert_mentions, _recordings_of, apply_decisions,
                                      derive_pending, insert_details, person_rows, relink_recordings)
from catalogue.labels import default_registry
from catalogue.matrix_keys import matrix_normalizer_version
from catalogue.name_linking import link_by_name
from catalogue.persons import backfill_roles, create_persons_from_hints, resolve_credits
from catalogue.progress import Progress
from catalogue.rederive_credits import _stored_rows
from catalogue.renormalize import _merge

log = logging.getLogger("catalogue.rederive_sides")
EMPTIED_LIMIT = 500   # more recordings left without mentions and successor: the owner decides first (design)


@dataclass
class SidesReport:
    records_read: int = 0
    records_rewritten: int = 0
    mentions_before: int = 0      # mentions deleted from rewritten records
    mentions_after: int = 0       # mentions inserted for them
    recordings_emptied: int = 0   # recordings that held a deleted mention, now hold none and have no single successor
    recordings_redirected: int = 0   # recordings that held a deleted mention, now hold none and were redirected
    work_recheck_rows: int = 0    # work_recheck rows written (inserted or extended)
    records_sides_not_in_tracks: int = 0   # rewritten records whose identifier sides are not all track sides
    records_total: int = 0        # non-withdrawn Discogs records (not capped by --limit)
    seconds: float = 0.0

    @property
    def recordings_emptied_estimate(self) -> int:
        """recordings_emptied extrapolated from the records read to all records."""
        if not self.records_read:
            return 0
        return round(self.recordings_emptied * self.records_total / self.records_read)


def _identifier_sides(payload: dict) -> set[str]:
    """The sides the matrix identifiers of a release name (e.g. "1" for "Runout 1")."""
    return {side for ident in payload.get("identifiers") or []
            if ident.get("type") == discogs.MATRIX_TYPE and (ident.get("value") or "").strip()
            for side in [discogs.side_of(ident.get("desc"))[0]] if side}


def _shape(side_uncertain: bool, title: str | None, variants, persons: list[tuple]) -> tuple:
    """The compared columns of one mention; credit rows without their mention id."""
    return side_uncertain, title, list(variants), [row[1:] for row in persons]


def _changed(pending, stored: list[dict], stored_rows: dict[int, list[tuple]]) -> bool:
    """Whether the derived mentions of one record differ from its stored ones."""
    if len(pending) != len(stored):
        return True
    derived = {(p.data.matrix_raw, p.data.side): _shape(
        p.data.side_uncertain, p.data.title,
        list(p.data.matrix_variants) + p.variants, person_rows(p, 0)) for p in pending}
    current = {(m["matrix_raw"], m["side"]): _shape(
        m["side_uncertain"], m["title"], m["matrix_variants"], stored_rows[m["id"]])
        for m in stored}
    return derived != current


def _note_works(conn, record_ids: list[int]) -> int:
    """Upsert work_recheck for these records: the local works their mentions link to
    (method 'local') and those mentions' unmatched keys. Returns the rows written."""
    rows = conn.execute(
        "with w as (select m.source_record_id rid, array_agg(distinct mw.work_id) ids from mention m"
        "   join mention_work mw on mw.mention_id = m.id"
        "   where m.source_record_id = any(%(ids)s) and mw.method = 'local' group by 1),"
        " k as (select m.source_record_id rid, array_agg(distinct key) keys from mention m"
        "   join mention_work_state s on s.mention_id = m.id cross join unnest(s.unmatched_keys) key"
        "   where m.source_record_id = any(%(ids)s) group by 1)"
        " insert into work_recheck (source_record_id, work_ids, keys)"
        " select coalesce(w.rid, k.rid), coalesce(w.ids, '{}'), coalesce(k.keys, '{}') from w full join k on k.rid = w.rid"
        " on conflict (source_record_id) do update set"
        "   work_ids = array(select distinct x from unnest(work_recheck.work_ids || excluded.work_ids) x order by x),"
        "   keys = array(select distinct x from unnest(work_recheck.keys || excluded.keys) x order by x)"
        " returning source_record_id", {"ids": record_ids}).fetchall()
    return len(rows)


def _redirect_emptied(conn, old_mentions: list[dict], report: SidesReport) -> set[int]:
    """Redirect each recording of the deleted mentions that now holds no mention to its single
    successor (see the module docstring); count the others. Returns the recordings whose
    mentions or redirects changed, for relinking."""
    raws = defaultdict(set)   # old recording -> {(source_record_id, matrix_raw)} that pointed at it
    for m in old_mentions:
        for rid in {m["recording_id"], m["own_recording_id"]} - {None}:
            raws[rid].add((m["source_record_id"], m["matrix_raw"]))
    if not raws:
        return set()
    empty = [r["id"] for r in conn.execute(
        "select r.id from recording r where r.id = any(%s)"
        " and not exists (select 1 from mention m where m.recording_id = r.id)"
        " and not exists (select 1 from mention m where m.own_recording_id = r.id)", (sorted(raws),))]
    if not empty:
        return set()
    pairs = [(rid, record, raw) for rid in empty for record, raw in raws[rid] if raw]
    successors = defaultdict(set)
    if pairs:
        rids, records, values = (list(col) for col in zip(*pairs))
        for r in conn.execute(
                "select o.rid, coalesce(d.new_id, x.own) successor"
                " from unnest(%s::bigint[], %s::bigint[], %s::text[]) o(rid, record, raw)"
                " join mention m on m.source_record_id = o.record"
                "   and (m.matrix_raw = o.raw or o.raw = any(m.matrix_variants))"
                " cross join lateral (select coalesce(m.own_recording_id, m.recording_id) own) x"
                " left join recording_redirect d on d.old_id = x.own"
                " where x.own is not null", (rids, records, values)):
            successors[r["rid"]].add(r["successor"])
    affected = set()
    for rid in empty:
        found = successors[rid] - {rid}
        if len(found) == 1:
            [survivor] = found
            affected |= _merge(conn, rid, survivor) | {survivor}
            report.recordings_redirected += 1
        else:
            report.recordings_emptied += 1
    return affected


def _rewrite(conn, source_id: int, changed: list[tuple[dict, list]], version: str, report: SidesReport) -> None:
    """Replace the mentions of the changed records with the derived ones, as _import_batch does."""
    ids = [rec["id"] for rec, _ in changed]
    report.work_recheck_rows += _note_works(conn, ids)
    old_recordings = _recordings_of(conn, ids)
    old_mentions = conn.execute("select source_record_id, matrix_raw, recording_id, own_recording_id from mention"
                                " where source_record_id = any(%s)", (ids,)).fetchall()
    report.mentions_before += conn.execute("delete from mention where source_record_id = any(%s)",
                                           (ids,)).rowcount
    pending = [p for _, derived in changed for p in derived]
    affected = set(old_recordings)
    if pending:
        keys = {p.key.key: p.key for p in pending if p.key.linkable}
        from catalogue.merge_recordings import linked_target   # merge_recordings imports flow
        recordings = _get_recordings(conn, keys)
        linked = linked_target(conn, recordings.values())
        mention_ids = _insert_mentions(conn, pending, recordings, version, linked)
        insert_details(conn, pending, mention_ids)
        affected |= {linked.get(rid, rid) for rid in recordings.values()}
        report.mentions_after += len(mention_ids)
    affected |= apply_decisions(conn, source_id, [rec["external_id"] for rec, _ in changed])
    affected |= _redirect_emptied(conn, old_mentions, report)
    relink_recordings(conn, affected)


def rederive_sides(conn, *, batch_size: int = 1000, limit: int | None = None, dry_run: bool = False) -> SidesReport:
    """Rewrite the Discogs records whose derived mentions differ from the stored ones.
    One commit per batch; on dry_run every batch is rolled back."""
    started = time.monotonic()
    source_id = conn.execute("select id from source where code = %s", (discogs.SOURCE_CODE,)).fetchone()["id"]
    if conn.execute("select count(*) n from work_link_decision d where d.source_id = %s and d.matrix_raw = ''",
                    (source_id,)).fetchone()["n"] > 0:
        raise RuntimeError("work decisions on Discogs records without matrix: ask the owner (#77)")
    registry = default_registry()
    version = matrix_normalizer_version(registry)
    report, last = SidesReport(), 0
    total = report.records_total = conn.execute(
        "select count(*) n from source_record where source_id = %s and withdrawn_at is null",
        (source_id,)).fetchone()["n"]
    if limit is not None:
        total = min(total, limit)
    conn.rollback()   # no transaction open between batches
    progress = Progress("discogs: records compared", total, every=0)
    while report.records_read < total:
        records = conn.execute(
            "select id, external_id, payload from source_record where source_id = %s and withdrawn_at is null"
            " and id > %s order by id limit %s",
            (source_id, last, min(batch_size, total - report.records_read))).fetchall()
        if not records:
            break
        last = records[-1]["id"]
        report.records_read += len(records)
        stored: dict[int, list[dict]] = {r["id"]: [] for r in records}
        for m in conn.execute("select id, source_record_id, matrix_raw, side, side_uncertain, title, matrix_variants"
                              " from mention where source_record_id = any(%s)", ([r["id"] for r in records],)):
            stored[m["source_record_id"]].append(m)
        stored_rows = _stored_rows(conn, [m["id"] for ms in stored.values() for m in ms])
        changed = []
        for rec in records:
            derived = derive_pending(discogs, rec["id"], rec["external_id"], rec["payload"], registry)
            if _changed(derived, stored[rec["id"]], stored_rows):
                changed.append((rec, derived))
                if not _identifier_sides(rec["payload"]) <= set(discogs.track_sides(rec["payload"])):
                    report.records_sides_not_in_tracks += 1
        if changed:
            report.records_rewritten += len(changed)
            _rewrite(conn, source_id, changed, version, report)
        if dry_run:
            conn.rollback()
        else:
            conn.commit()
        progress.advance(len(records))
    report.seconds = time.monotonic() - started
    return report


def run(batch_size: int = 1000, limit: int | None = None, dry_run: bool = False) -> None:
    """Rewrite the changed records under the pipeline lock, then (unless dry_run) resolve
    persons, link credits, backfill roles, link by name and store the figures, like an import."""
    started = time.monotonic()
    with connect() as conn, pipeline_lock(conn):
        report = rederive_sides(conn, batch_size=batch_size, limit=limit, dry_run=dry_run)
        print(f"discogs: records read: {report.records_read}, records rewritten: {report.records_rewritten},"
              f" mentions before: {report.mentions_before}, after: {report.mentions_after},"
              f" recordings redirected: {report.recordings_redirected},"
              f" recordings emptied: {report.recordings_emptied}, work_recheck rows: {report.work_recheck_rows},"
              f" identifier sides not in tracks: {report.records_sides_not_in_tracks}"
              f" ({report.seconds:.0f} s{', dry run, nothing written' if dry_run else ''})")
        emptied = report.recordings_emptied
        if limit is not None:
            emptied = report.recordings_emptied_estimate
            print(f"discogs: recordings emptied (extrapolated to {report.records_total} records): {emptied}")
        if emptied > EMPTIED_LIMIT:
            log.warning("%s recordings left without mentions and without a single successor:"
                        " stop and ask the owner before a real run", emptied)
        if dry_run:
            return
        step = time.monotonic()
        print("persons created:", create_persons_from_hints(conn), "credits linked:", resolve_credits(conn),
              f"({time.monotonic() - step:.0f} s)")
        step = time.monotonic()
        print("roles backfilled:", backfill_roles(conn), f"({time.monotonic() - step:.0f} s)")
        step = time.monotonic()
        print("linked by name:", link_by_name(conn), f"({time.monotonic() - step:.0f} s)")
        step = time.monotonic()
        refresh_figures(conn)
        print(f"figures stored ({time.monotonic() - step:.0f} s)")
    print(f"done in {time.monotonic() - started:.0f} s")


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="python -m catalogue.rederive_sides")
    parser.add_argument("--batch-size", type=int, default=1000, help="records per commit")
    parser.add_argument("--limit", type=int, help="only the first N records by id (runtime estimate)")
    parser.add_argument("--dry-run", action="store_true", help="roll every batch back, write nothing")
    args = parser.parse_args(argv)
    run(args.batch_size, args.limit, args.dry_run)


if __name__ == "__main__":
    main()

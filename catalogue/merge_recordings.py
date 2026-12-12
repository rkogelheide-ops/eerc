"""Merge recordings with the same matrix in different label scopes on evidence (issue #104 part a).

Spec docs/superpowers/specs/2026-12-12-matrix-series-design.md, "Part 2", "The job".

The job computes the desired state from the current data and writes only the difference:

1. Evidence for every candidate pair (catalogue.recording_evidence; read-only, in pair
   batches of at most EVIDENCE_BATCH). Strong pairs are kept, weak ones only counted.
2. Strong pairs become groups (plan_groups); every member other than the group's target
   gets a desired link {from_id: into_id}. Held-back groups (too many scopes) get none.
3. Diff with the stored recording_link rows of origin 'evidence':
   - a stored link no longer desired is undone: its mentions move back to their own
     recording, the link row goes, and the redirect goes too if the old recording has
     mentions again (otherwise it stays: the old URL still leads somewhere);
   - every desired link is (re-)applied: the key's mentions move to into_id and remember
     their own recording in own_recording_id (only rows that differ are written, so this
     also moves mentions that renormalize or an import put back), the link row and the
     redirect from_id -> into_id are upserted.

Undos run first, then the groups, batch_size links or groups per commit. Unlike
renormalize's merge the merged-away recording row is kept, so an undo gives the key its
old id and URL back. Links of origin 'decision' are never touched, and a key with one is
not linked on evidence. A stopped run resumes by running again; a repeat run writes
nothing. --dry-run rolls every batch back (runtime estimate), --limit caps the candidate
pairs looked at (dry run only: a limited real run would undo every link outside the limit).

Usage: python -m catalogue.merge_recordings [--batch-size N] [--limit N] [--dry-run]
       (uses CATALOGUE_DATABASE_URL)
"""

import argparse
import json
import logging
from collections.abc import Iterable

from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.importers.flow import relink_recordings
from catalogue.progress import Progress
from catalogue.recording_evidence import Group, PairEvidence, candidate_pairs, classify, pair_evidence, plan_groups

log = logging.getLogger("catalogue.merge_recordings")

# pair_evidence's cost grows with the square of its batch: keep batches small.
EVIDENCE_BATCH = 1000
# Notes kept for the import_run row.
MAX_NOTES = 1000


def linked_target(conn, ids: Iterable[int]) -> dict[int, int]:
    """{recording id: into_id} for those of these recordings that are merged into another one
    (recording_link, any origin). A mention whose own recording is linked belongs on into_id,
    with own_recording_id = its own recording; import, hand decisions and renormalize use this."""
    ids = sorted({i for i in ids if i is not None})
    if not ids:
        return {}
    return {r["from_id"]: r["into_id"] for r in conn.execute(
        "select from_id, into_id from recording_link where from_id = any(%s)", (ids,))}


def _pair_json(p: PairEvidence) -> dict:
    return {"a": p.a, "b": p.b, "title": round(p.title, 3), "performer": p.performer, "work": p.work}


def _desired_links(groups: list[Group]) -> dict[int, tuple[int, dict]]:
    """{from_id: (into_id, evidence)} for every member other than its group's target."""
    links = {}
    for g in groups:
        for m in g.members:
            if m != g.target:
                pairs = [_pair_json(p) for p in g.pairs if m in (p.a, p.b)]
                links[m] = (g.target, {"pairs": pairs})
    return links


def _mention_counts(conn, keys: list[int]) -> dict[int, int]:
    """Mentions per key: those whose own recording (coalesce(own_recording_id, recording_id)) it is."""
    rows = conn.execute(
        "select k.id, (select count(*) from mention m where m.recording_id = k.id and m.own_recording_id is null)"
        " + (select count(*) from mention m where m.own_recording_id = k.id) n"
        " from unnest(%s::bigint[]) k(id)", (keys,))
    return {r["id"]: r["n"] for r in rows}


def _undo(conn, links: list[tuple[int, int]]) -> tuple[int, set[int]]:
    """Undo these stored links (from_id, into_id); returns (mentions moved, touched recordings). No commit."""
    froms = [f for f, _ in links]
    moved = conn.execute("update mention set recording_id = own_recording_id, own_recording_id = null"
                         " where own_recording_id = any(%s)", (froms,)).rowcount
    conn.execute("delete from recording_link where origin = 'evidence' and from_id = any(%s)", (froms,))
    # Ruling: the redirect goes only when the old recording has mentions again.
    conn.execute("delete from recording_redirect r where r.old_id = any(%s)"
                 " and exists (select 1 from mention m where m.recording_id = r.old_id)", (froms,))
    return moved, set(froms) | {i for _, i in links}


def _apply(conn, links: list[tuple[int, int, dict]], stored: dict[int, int]) -> tuple[int, set[int]]:
    """Apply these desired links (from_id, into_id, evidence); returns (mentions moved, touched). No commit."""
    froms, intos = [f for f, _, _ in links], [i for _, i, _ in links]
    evidence = [json.dumps(e, sort_keys=True) for _, _, e in links]
    # A target is live: a redirect left on it by an earlier undo would hide it (or make a cycle).
    conn.execute("delete from recording_redirect where old_id = any(%s)", (sorted(set(intos)),))
    touched: set[int] = set()
    moved = 0
    # Two statements, so each uses an index: mentions merged before (own_recording_id set)
    # and mentions still on their own recording.
    for where in ("m.own_recording_id = u.from_id and m.recording_id is distinct from u.into_id",
                  "m.own_recording_id is null and m.recording_id = u.from_id"):
        rows = conn.execute(f"update mention m set recording_id = u.into_id, own_recording_id = u.from_id"
                            f" from unnest(%s::bigint[], %s::bigint[]) u(from_id, into_id)"
                            f" where {where} returning u.from_id, u.into_id", (froms, intos)).fetchall()
        moved += len(rows)
        touched |= {r["from_id"] for r in rows} | {r["into_id"] for r in rows}
    # A changed link leaves its old target with fewer mentions.
    touched |= {stored[f] for f in froms if f in stored}
    conn.execute("insert into recording_link (from_id, into_id, origin, evidence)"
                 " select u.from_id, u.into_id, 'evidence', u.evidence"
                 " from unnest(%s::bigint[], %s::bigint[], %s::jsonb[]) u(from_id, into_id, evidence)"
                 " on conflict (from_id) do update set into_id = excluded.into_id, evidence = excluded.evidence,"
                 " linked_at = now()"
                 " where recording_link.origin = 'evidence' and (recording_link.into_id <> excluded.into_id"
                 " or recording_link.evidence <> excluded.evidence)", (froms, intos, evidence))
    conn.execute("insert into recording_redirect (old_id, new_id)"
                 " select * from unnest(%s::bigint[], %s::bigint[])"
                 " on conflict (old_id) do update set new_id = excluded.new_id, merged_at = now()"
                 " where recording_redirect.new_id <> excluded.new_id", (froms, intos))
    return moved, touched


def _finish_batch(conn, touched: set[int], dry_run: bool) -> None:
    relink_recordings(conn, touched)
    if dry_run:
        conn.rollback()
    else:
        conn.commit()


def merge_recordings(conn, *, batch_size: int = 5000, limit: int | None = None, dry_run: bool = False) -> dict:
    """Merge on strong evidence, undo vanished merges (see top of file); returns the totals."""
    result = {"pairs": 0, "strong": 0, "weak": 0, "groups": 0, "held_back": 0,
              "merged": 0, "undone": 0, "moved_mentions": 0}
    notes: list[str] = []

    # 1. Evidence. The candidate pairs come in one query: paging would repeat its self-join per page.
    pairs = candidate_pairs(conn, limit=limit)
    result["pairs"] = len(pairs)
    progress = Progress("merge-recordings evidence", len(pairs))
    strong: list[PairEvidence] = []
    for start in range(0, len(pairs), EVIDENCE_BATCH):
        chunk = pairs[start:start + EVIDENCE_BATCH]
        for e in pair_evidence(conn, chunk):
            kind = classify(e)
            if kind == "strong":
                strong.append(e)
            elif kind == "weak":
                result["weak"] += 1
        progress.advance(len(chunk))
    log.info("%s", progress.line())
    conn.rollback()    # read-only so far: end the transaction
    result["strong"] = len(strong)

    # 2. Groups and desired links.
    keys = sorted({k for p in strong for k in (p.a, p.b)})
    merged_groups, held_back = plan_groups(strong, _mention_counts(conn, keys))
    result["groups"], result["held_back"] = len(merged_groups), len(held_back)
    decided = {r["from_id"] for r in conn.execute("select from_id from recording_link where origin = 'decision'")}
    desired = {f: v for f, v in _desired_links(merged_groups).items() if f not in decided}

    # 3. Diff with the stored evidence links. A limited (dry) run sees only some keys:
    # it leaves the links of the others alone.
    seen = {k for p in pairs for k in p}
    stored = {r["from_id"]: r["into_id"] for r in conn.execute(
        "select from_id, into_id from recording_link where origin = 'evidence'")
        if limit is None or r["from_id"] in seen}
    conn.rollback()
    stale = sorted((f, i) for f, i in stored.items() if f not in desired)

    progress = Progress("merge-recordings undo", len(stale))
    for start in range(0, len(stale), batch_size):
        batch = stale[start:start + batch_size]
        moved, touched = _undo(conn, batch)
        _finish_batch(conn, touched, dry_run)
        result["undone"] += len(batch)
        result["moved_mentions"] += moved
        for f, i in batch:
            if len(notes) < MAX_NOTES:
                notes.append(f"undone: recording {f} no longer merged into {i}")
        progress.advance(len(batch))
    if stale:
        log.info("%s", progress.line())

    progress = Progress("merge-recordings groups", len(merged_groups))
    for start in range(0, len(merged_groups), batch_size):
        groups = merged_groups[start:start + batch_size]
        links = [(m, *desired[m]) for g in groups for m in g.members if m in desired]
        moved, touched = _apply(conn, links, stored) if links else (0, set())
        _finish_batch(conn, touched, dry_run)
        changed = [(f, i) for f, i, _ in links if stored.get(f) != i]
        result["merged"] += len(changed)
        result["moved_mentions"] += moved
        for f, i in changed:
            if len(notes) < MAX_NOTES:
                notes.append(f"merged recording {f} into {i}")
        progress.advance(len(groups))
    if merged_groups:
        log.info("%s", progress.line())

    if not dry_run and (result["merged"] or result["undone"] or result["moved_mentions"]):
        summary = ", ".join(f"{k} {v}" for k, v in result.items())
        conn.execute("insert into import_run (source_id, finished_at, status, n_changed, note)"
                     " values (null, now(), 'done', %s, %s)",
                     (result["moved_mentions"], "\n".join([f"merge-recordings: {summary}"] + notes)))
        conn.commit()
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="catalogue.merge_recordings")
    parser.add_argument("--batch-size", type=int, default=5000, help="groups per commit")
    parser.add_argument("--limit", type=int, default=None, help="only N candidate pairs (runtime estimate)")
    parser.add_argument("--dry-run", action="store_true", help="roll every batch back, write nothing")
    args = parser.parse_args(argv)
    if args.limit is not None and not args.dry_run:
        parser.error("--limit needs --dry-run (a limited run would undo the links outside the limit)")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    # A dry run holds the lock too: it reads a consistent state.
    with connect() as conn, pipeline_lock(conn):
        result = merge_recordings(conn, batch_size=args.batch_size, limit=args.limit, dry_run=args.dry_run)
        if not args.dry_run:
            refresh_figures(conn)
    print(result)


if __name__ == "__main__":
    main()

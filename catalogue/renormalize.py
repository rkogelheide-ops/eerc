"""Re-normalise mentions after a matrix key rule change (data model design, section 8).

Recordings whose mentions now share a key are merged (lowest ID survives, the
others redirect to it). When the mentions of one recording get different keys,
the group holding the anchor keeps the ID and the others move to their own
recording, with a "see also" row in recording_split. No ID stops resolving.

A mention is stale when its normalizer_version differs from the current one
(catalogue.matrix_keys.matrix_normalizer_version: rules version + labels.csv digest).
The job works in batches with one commit each: a batch is a set of recordings that
still have stale mentions (all their stale mentions together), then stale mentions
without a recording. A stopped run resumes where it stopped; a repeat run finds
nothing. --dry-run rolls every batch back (runtime estimate), --limit caps the
mentions looked at.

Recordings merged across labels (recording_link, merge-recordings) are taken apart first:
before the first batch every evidence link whose recording or target has stale mentions
is undone for its mentions (back to own_recording_id, so they are re-keyed as their own
recording's), while the link rows stay. Run merge-recordings after renormalize: it
re-applies the links that are still backed by evidence, with the same IDs. A merge here
that deletes a linked recording re-points or drops its links (see _merge).

Usage: python -m catalogue.renormalize [--batch-size N] [--limit N] [--dry-run]
       (uses CATALOGUE_DATABASE_URL)
"""

import argparse
import logging
from collections import defaultdict
from collections.abc import Callable

from catalogue.catalog import catalog_normalizer_version
from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.importers.flow import _get_recordings, apply_decisions, relink_recordings
from catalogue.labels import Registry, default_registry
from catalogue.linking import LinkInput, choose_anchor
from catalogue.matrix import MatrixKey
from catalogue.matrix_keys import MENTION_LABEL_ID_SQL, derive_key, matrix_normalizer_version, stored_match
from catalogue.progress import Progress

log = logging.getLogger("catalogue.renormalize")


class StaleIssuesError(RuntimeError):
    """record_issue rows are older than labels.csv: run catalog-keys first."""

# Merge/split notes kept in the result and the import_run note.
MAX_NOTES = 1000

STALE_COLUMNS = ("m.id, m.recording_id, m.matrix_raw, m.label, m.catalog_no, m.matrix_variants, m.link_status,"
                 " m.take, m.matrix_uncertain,"
                 f" r.source_id, r.external_id, {MENTION_LABEL_ID_SQL} label_id")


def stored_key_for(registry: Registry) -> Callable[[dict], MatrixKey]:
    """The key of a stored mention row (STALE_COLUMNS), as the import would build it."""
    def key_for(row: dict) -> MatrixKey:
        return derive_key(row["matrix_raw"], label=row["label"], catalog_no=row["catalog_no"],
                          match=stored_match(registry, row["label"], row["label_id"]),
                          variants=row["matrix_variants"] or ())
    return key_for


def _note(result: dict, text: str) -> None:
    if len(result["notes"]) < MAX_NOTES:
        result["notes"].append(text)


def _merge(conn, loser: int, survivor: int) -> set[int]:
    """Move everything from loser to survivor, leave a redirect, delete the loser row.

    Links (recording_link) stay valid: links into the loser point at the survivor, the
    loser's own link goes and so does a link that would join the survivor with itself;
    mentions merged away from the loser come back to the survivor. merge-recordings
    recomputes the links on its next run. Returns the other recordings whose mentions moved."""
    touched = {r["recording_id"] for r in conn.execute(
        "update mention m set recording_id = %s, own_recording_id = null where own_recording_id = %s"
        " returning (select recording_id from mention o where o.id = m.id) recording_id", (survivor, loser))}
    conn.execute("update mention set recording_id = %(s)s, own_recording_id = nullif(own_recording_id, %(s)s)"
                 " where recording_id = %(l)s", {"s": survivor, "l": loser})
    # The loser's own link and a link from the survivor into the loser go before the re-point:
    # the latter would become survivor -> survivor, which the check constraint refuses (#196).
    conn.execute("delete from recording_link where from_id = %(l)s or (from_id = %(s)s and into_id = %(l)s)",
                 {"l": loser, "s": survivor})
    conn.execute("update recording_link set into_id = %s where into_id = %s", (survivor, loser))
    # Decisions are keyed by matrix_raw: on a record with several mentions with matrix_raw = '' (Discogs sides without a matrix, #77) a decision applies to all of them.
    conn.execute("delete from link_decision d where d.recording_id = %s and exists (select 1 from link_decision s"
                 " where s.recording_id = %s and s.source_id = d.source_id and s.external_id = d.external_id"
                 " and s.matrix_raw = d.matrix_raw)", (loser, survivor))
    conn.execute("update link_decision set recording_id = %s where recording_id = %s", (survivor, loser))
    swap = "case when {col} = %(l)s then %(s)s else {col} end"
    new_from, new_to = swap.format(col="from_id"), swap.format(col="to_id")
    conn.execute(f"insert into recording_split (from_id, to_id, split_at, run_note)"
                 f" select {new_from}, {new_to}, split_at, run_note from recording_split"
                 f" where (from_id = %(l)s or to_id = %(l)s) and {new_from} <> {new_to}"
                 f" on conflict do nothing", {"l": loser, "s": survivor})
    conn.execute("delete from recording_split where from_id = %(l)s or to_id = %(l)s", {"l": loser})
    conn.execute("update recording_redirect set new_id = %s where new_id = %s", (survivor, loser))
    # The loser may have a redirect of its own from a link; the survivor must not point at itself.
    conn.execute("insert into recording_redirect (old_id, new_id) values (%s, %s)"
                 " on conflict (old_id) do update set new_id = excluded.new_id, merged_at = now()", (loser, survivor))
    conn.execute("delete from recording_redirect where old_id = new_id")
    conn.execute("delete from recording where id = %s", (loser,))
    return touched - {loser, survivor}


def _plan(members, keys, current):
    """Per old recording: (anchor group's key, {new key or None: [mention ids]})."""
    plans = {}
    by_recording = defaultdict(list)
    for m in members:
        by_recording[m["recording_id"]].append(m)
    for rid, ms in by_recording.items():
        # A hand link may join a mention with another key to this recording, so the
        # key is decided by the mentions without one (by all if every one has one),
        # and hand-linked mentions stay with the recording.
        plain = [m for m in ms if not m["hand"]] or ms
        hand = [m for m in ms if m not in plain]
        groups = defaultdict(list)
        for m in plain:
            k = keys.get(m["id"])
            group = current[rid] if k is None else (k.key if k.linkable else None)
            groups[group].append(m["id"])
        anchor = choose_anchor([LinkInput(m["id"], m["source_record_id"], m["source_id"], m["holding"], m["title"],
                                          m["matrix_uncertain"], m["withdrawn"], m["hand"]) for m in plain])
        anchor_key = next((g for g, ids in groups.items() if anchor and anchor.mention_id in ids), None)
        if anchor_key is None:
            named = [g for g in groups if g]
            anchor_key = current[rid] if current[rid] in groups else (
                min(named, key=lambda g: min(groups[g])) if named else None)
        if hand:
            groups[anchor_key if anchor_key is not None else current[rid]].extend(m["id"] for m in hand)
        plans[rid] = (anchor_key, groups)
    return plans


def _rekey(conn, stale: list[dict], key_for: Callable[[dict], MatrixKey], version: str, result: dict) -> None:
    """Give these stale mentions their keys; merge and split their recordings. No commit."""
    keys = {m["id"]: key_for(m) for m in stale}
    # One set-based statement each: the version for all, take and flag only where they changed.
    conn.execute("update mention set normalizer_version = %s where id = any(%s)", (version, list(keys)))
    changed = [(m["id"], keys[m["id"]]) for m in stale
               if (m["take"], m["matrix_uncertain"]) != (keys[m["id"]].take, keys[m["id"]].uncertain)]
    if changed:
        conn.execute("update mention m set take = u.take, matrix_uncertain = u.uncertain"
                     " from unnest(%s::bigint[], %s::smallint[], %s::boolean[]) u(id, take, uncertain)"
                     " where m.id = u.id",
                     ([mid for mid, _ in changed], [k.take for _, k in changed], [k.uncertain for _, k in changed]))
    result["renormalised"] += len(stale)

    old_ids = sorted({m["recording_id"] for m in stale if m["recording_id"] is not None})
    rows = conn.execute("select id, matrix_key, family, prefix, number, suffix from recording"
                        " where id = any(%s)", (old_ids,)).fetchall()
    current = {r["id"]: r["matrix_key"] for r in rows}
    # Decisions are keyed by matrix_raw: on a record with several mentions with matrix_raw = '' (Discogs sides without a matrix, #77) a decision applies to all of them.
    members = conn.execute(
        "select m.id, m.recording_id, m.source_record_id, r.source_id, s.kind = 'holding' holding, m.title,"
        " m.matrix_uncertain, r.withdrawn_at is not null withdrawn,"
        " exists (select 1 from link_decision d where d.source_id = r.source_id and d.external_id = r.external_id"
        "   and d.matrix_raw = m.matrix_raw and d.recording_id = coalesce(m.own_recording_id, m.recording_id)"
        "   and d.status = 'confirmed') hand"
        " from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " where m.recording_id = any(%s)", (old_ids,)).fetchall()
    # Keys of the current recordings too: up-to-date mentions may need theirs re-created.
    # A raw-key recording (no number) keeps its stored raw text, so its key rebuilds unchanged.
    key_objects: dict[str, MatrixKey] = {
        r["matrix_key"]: MatrixKey(family=r["family"], raw=r["matrix_key"].split("|raw:", 1)[1] if not r["number"] else "",
                                   scope=r["matrix_key"].split("|", 1)[0],
                                   prefix=r["prefix"], number=r["number"], suffix=r["suffix"]) for r in rows}
    key_objects.update({k.key: k for k in keys.values() if k.linkable})
    plans = _plan(members, keys, current)

    # Free the keys of recordings that move, then give every claimed key one survivor.
    # Set-based statements: a re-key of all data moves most recordings (scope change).
    moving = [rid for rid, (anchor_key, _) in plans.items() if anchor_key is not None and anchor_key != current[rid]]
    if moving:
        conn.execute("update recording set matrix_key = 'renorm:' || id where id = any(%s)", (moving,))
    claims = defaultdict(set)
    for rid, (anchor_key, _) in plans.items():
        if anchor_key is not None:
            claims[anchor_key].add(rid)
    holders = {r["matrix_key"]: r["id"] for r in conn.execute(
        "select id, matrix_key from recording where matrix_key = any(%s)", (sorted(claims),))}
    survivor_of = {}
    touched_by_merge: set[int] = set()
    for key, rids in sorted(claims.items()):
        candidates = set(rids) | ({holders[key]} if key in holders else set())
        survivor = min(candidates)
        for loser in sorted(candidates - {survivor}):
            touched_by_merge |= _merge(conn, loser, survivor)
            result["merged"] += 1
            _note(result, f"merged recording {loser} into {survivor} ({key})")
        survivor_of[key] = survivor
    renamed = [(survivor_of[key], key_objects[key]) for key in survivor_of if key in key_objects]
    if renamed:
        conn.execute("update recording r set matrix_key = u.key, family = u.family, prefix = u.prefix,"
                     " number = u.number, suffix = u.suffix"
                     " from unnest(%s::bigint[], %s::text[], %s::text[], %s::text[], %s::text[], %s::text[])"
                     " u(id, key, family, prefix, number, suffix) where r.id = u.id",
                     ([rid for rid, _ in renamed], [k.key for _, k in renamed], [k.family for _, k in renamed],
                      [k.prefix for _, k in renamed], [k.number for _, k in renamed], [k.suffix for _, k in renamed]))

    # Recordings for keys no recording holds yet: the split groups and newly linked mentions.
    new_keys = {key: key_objects[key] for _, (_, groups) in plans.items() for key in groups
                if key is not None and key not in survivor_of}
    newly_linked = [m for m in stale if m["recording_id"] is None and keys[m["id"]].linkable
                    and m["link_status"] != "rejected"]
    new_keys.update({keys[m["id"]].key: keys[m["id"]] for m in newly_linked if keys[m["id"]].key not in survivor_of})
    target_of = {**_get_recordings(conn, new_keys), **survivor_of}

    # Put every group where its key says; groups other than the anchor's are splits.
    touched = set(old_ids) | set(survivor_of.values()) | touched_by_merge
    moves, unlinked, splits = [], [], []
    for rid, (anchor_key, groups) in plans.items():
        home = survivor_of.get(anchor_key, rid)
        for key, mids in groups.items():
            if key is None:
                unlinked += mids
                continue
            target = target_of[key]
            moves += [(mid, target) for mid in mids]
            touched.add(target)
            if key != anchor_key and target != home:
                splits.append((home, target, f"normalizer {version}"))
                result["split"] += 1
                _note(result, f"split recording {home}: mentions with key {key} moved to {target}")
    # Mentions that had no recording and now have a key get one (rejected ones stay unlinked).
    for m in newly_linked:
        moves.append((m["id"], target_of[keys[m["id"]].key]))
        touched.add(target_of[keys[m["id"]].key])
    if unlinked:
        conn.execute("update mention set recording_id = null, own_recording_id = null, link_status = null,"
                     " link_method = null, link_confidence = null where id = any(%s)", (unlinked,))
    if moves:
        # A mention placed by its key is on its own recording. A hand-confirmed one keeps its
        # own_recording_id: an earlier batch's apply_decisions may have put it on a link target
        # as its decided row's, and only that batch's records get their decisions re-applied.
        hand = {m["id"] for m in members if m["hand"]}
        conn.execute("update mention m set recording_id = u.target,"
                     " own_recording_id = case when u.hand then m.own_recording_id end"
                     " from unnest(%s::bigint[], %s::bigint[], %s::boolean[]) u(id, target, hand) where m.id = u.id"
                     " and (m.recording_id is distinct from u.target or (m.own_recording_id is not null and not u.hand))",
                     ([mid for mid, _ in moves], [t for _, t in moves], [mid in hand for mid, _ in moves]))
    if splits:
        with conn.cursor() as cur:
            cur.executemany("insert into recording_split (from_id, to_id, run_note) values (%s, %s, %s)"
                            " on conflict do nothing", splits)

    by_source = defaultdict(set)
    for m in stale:
        by_source[m["source_id"]].add(m["external_id"])
    for source_id, external_ids in by_source.items():
        touched |= apply_decisions(conn, source_id, sorted(external_ids))
    existing = {r["id"] for r in conn.execute("select id from recording where id = any(%s)", (sorted(touched),))}
    relink_recordings(conn, existing)


def _unmerge_stale(conn, version: str) -> int:
    """Undo, for their mentions, the evidence links whose recording or target has stale
    mentions (see top of file); the link rows stay. Returns the links undone. No commit."""
    links = conn.execute(
        "select l.from_id, l.into_id from recording_link l where l.origin = 'evidence' and exists"
        " (select 1 from mention m where m.recording_id in (l.from_id, l.into_id) and m.normalizer_version <> %s)",
        (version,)).fetchall()
    if not links:
        return 0
    froms = [r["from_id"] for r in links]
    conn.execute("update mention set recording_id = own_recording_id, own_recording_id = null"
                 " where own_recording_id = any(%s)", (froms,))
    # As merge-recordings' undo: the redirect goes when the old recording has mentions again
    # (merge-recordings puts it back with the link).
    conn.execute("delete from recording_redirect r where r.old_id = any(%s)"
                 " and exists (select 1 from mention m where m.recording_id = r.old_id)", (froms,))
    relink_recordings(conn, set(froms) | {r["into_id"] for r in links})
    log.info("undid %d recording links for re-keying; run merge-recordings afterwards", len(links))
    return len(links)


def _next_batch(conn, version: str, batch_size: int, after: tuple[int, int] | None) -> list[dict]:
    """Stale mentions of the next recordings, else the next stale mentions without one.

    after is a cursor (recording id, mention id) for dry runs, which roll back and so
    would find the same rows again; a real run selects afresh, because merges move stale
    mentions to recordings with lower IDs."""
    rec_after, mention_after = after or (-1, -1)
    rids = [r["recording_id"] for r in conn.execute(
        "select distinct recording_id from mention where normalizer_version <> %s and recording_id is not null"
        " and recording_id > %s order by recording_id limit %s", (version, rec_after, batch_size))]
    if rids:
        return conn.execute(f"select {STALE_COLUMNS} from mention m join source_record r on r.id = m.source_record_id"
                            " where m.normalizer_version <> %s and m.recording_id = any(%s)",
                            (version, rids)).fetchall()
    return conn.execute(f"select {STALE_COLUMNS} from mention m join source_record r on r.id = m.source_record_id"
                        " where m.normalizer_version <> %s and m.recording_id is null and m.id > %s"
                        " order by m.id limit %s", (version, mention_after, batch_size)).fetchall()


def renormalize(conn, *, registry: Registry | None = None, version: str | None = None, batch_size: int = 2000,
                limit: int | None = None, dry_run: bool = False,
                key_for: Callable[[dict], MatrixKey] | None = None) -> dict:
    """Re-key every stale mention in batches (see top of file); returns the totals."""
    registry = registry or default_registry()
    version = version or matrix_normalizer_version(registry)
    key_for = key_for or stored_key_for(registry)
    # Keys read the registry label ID of a mention from record_issue (MENTION_LABEL_ID_SQL),
    # which only catalog-keys brings up to date after a labels.csv change.
    stale_issues = conn.execute("select count(*) n from record_issue where normalizer_version <> %s",
                                (catalog_normalizer_version(registry),)).fetchone()["n"]
    if stale_issues:
        raise StaleIssuesError(f"{stale_issues} record_issue rows are older than labels.csv:"
                               " run catalog-keys first (python -m catalogue.jobs catalog-keys)")
    result = {"renormalised": 0, "merged": 0, "split": 0, "batches": 0, "unmerged": 0, "notes": []}
    # A dry run rolls this back with its first batch.
    result["unmerged"] = _unmerge_stale(conn, version)
    if result["unmerged"] and not dry_run:
        conn.commit()
    total = conn.execute("select count(*) n from mention where normalizer_version <> %s", (version,)).fetchone()["n"]
    if limit is not None:
        total = min(total, limit)
    progress = Progress("renormalize", total)
    after = (-1, -1) if dry_run else None
    while result["renormalised"] < total:
        stale = _next_batch(conn, version, batch_size, after)
        if not stale:
            break
        _rekey(conn, stale, key_for, version, result)
        result["batches"] += 1
        if dry_run:
            conn.rollback()
            # A batch holds either recordings' mentions or unlinked ones (see _next_batch).
            linked = [m["recording_id"] for m in stale if m["recording_id"] is not None]
            after = (max(linked), after[1]) if linked else (after[0], max(m["id"] for m in stale))
        else:
            conn.commit()
        progress.advance(len(stale))
        log.info("%s", progress.line())
    if dry_run:
        conn.rollback()     # the undo of the links too, if no batch ran
    if result["renormalised"] and not dry_run:
        conn.execute("insert into import_run (source_id, finished_at, status, n_changed, note)"
                     " values (null, now(), 'done', %s, %s)",
                     (result["renormalised"], "\n".join([f"re-normalised to {version}"] + result["notes"])))
        conn.commit()
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="catalogue.renormalize")
    parser.add_argument("--batch-size", type=int, default=2000)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    with connect() as conn, pipeline_lock(conn):
        result = renormalize(conn, batch_size=args.batch_size, limit=args.limit, dry_run=args.dry_run)
        if not args.dry_run:
            refresh_figures(conn)
    print({k: v for k, v in result.items() if k != "notes"})
    for note in result["notes"]:
        print(note)
    print("next: run merge-recordings (python -m catalogue.jobs merge-recordings) to merge recordings"
          " across labels again")


if __name__ == "__main__":
    main()

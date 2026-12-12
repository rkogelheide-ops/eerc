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

Usage: python -m catalogue.renormalize [--batch-size N] [--limit N] [--dry-run]
       (uses CATALOGUE_DATABASE_URL)
"""

import argparse
import logging
from collections import defaultdict
from collections.abc import Callable

from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.importers.flow import apply_decisions, relink_recordings
from catalogue.labels import Registry, default_registry
from catalogue.linking import LinkInput, choose_anchor
from catalogue.matrix import MatrixKey
from catalogue.matrix_keys import MENTION_LABEL_ID_SQL, derive_key, matrix_normalizer_version, stored_match
from catalogue.progress import Progress

log = logging.getLogger("catalogue.renormalize")

# Merge/split notes kept in the result and the import_run note.
MAX_NOTES = 1000

STALE_COLUMNS = ("m.id, m.recording_id, m.matrix_raw, m.label, m.catalog_no, m.matrix_variants, m.link_status,"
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


def _get_or_create(conn, key: MatrixKey) -> int:
    conn.execute("insert into recording (matrix_key, family, prefix, number, suffix) values (%s, %s, %s, %s, %s)"
                 " on conflict (matrix_key) do nothing", (key.key, key.family, key.prefix, key.number, key.suffix))
    return conn.execute("select id from recording where matrix_key = %s", (key.key,)).fetchone()["id"]


def _merge(conn, loser: int, survivor: int) -> None:
    """Move everything from loser to survivor, leave a redirect, delete the loser row."""
    conn.execute("update mention set recording_id = %s where recording_id = %s", (survivor, loser))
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
    conn.execute("insert into recording_redirect (old_id, new_id) values (%s, %s)", (loser, survivor))
    conn.execute("delete from recording where id = %s", (loser,))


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
    with conn.cursor() as cur:
        cur.executemany("update mention set normalizer_version = %s, take = %s, matrix_uncertain = %s where id = %s",
                        [(version, k.take, k.uncertain, mid) for mid, k in keys.items()])
    result["renormalised"] += len(stale)

    old_ids = sorted({m["recording_id"] for m in stale if m["recording_id"] is not None})
    rows = conn.execute("select id, matrix_key, family, prefix, number, suffix from recording"
                        " where id = any(%s)", (old_ids,)).fetchall()
    current = {r["id"]: r["matrix_key"] for r in rows}
    members = conn.execute(
        "select m.id, m.recording_id, m.source_record_id, r.source_id, s.kind = 'holding' holding, m.title,"
        " m.matrix_uncertain, r.withdrawn_at is not null withdrawn,"
        " exists (select 1 from link_decision d where d.source_id = r.source_id and d.external_id = r.external_id"
        "   and d.matrix_raw = m.matrix_raw and d.recording_id = m.recording_id and d.status = 'confirmed') hand"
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
    for rid, (anchor_key, _) in plans.items():
        if anchor_key is not None and anchor_key != current[rid]:
            conn.execute("update recording set matrix_key = %s where id = %s", (f"renorm:{rid}", rid))
    claims = defaultdict(set)
    for rid, (anchor_key, _) in plans.items():
        if anchor_key is not None:
            claims[anchor_key].add(rid)
    survivor_of = {}
    for key, rids in sorted(claims.items()):
        holder = conn.execute("select id from recording where matrix_key = %s", (key,)).fetchone()
        candidates = set(rids) | ({holder["id"]} if holder else set())
        survivor = min(candidates)
        for loser in sorted(candidates - {survivor}):
            _merge(conn, loser, survivor)
            result["merged"] += 1
            _note(result, f"merged recording {loser} into {survivor} ({key})")
        k = key_objects.get(key)
        if k is not None:
            conn.execute("update recording set matrix_key = %s, family = %s, prefix = %s, number = %s, suffix = %s"
                         " where id = %s", (k.key, k.family, k.prefix, k.number, k.suffix, survivor))
        survivor_of[key] = survivor

    # Put every group where its key says; groups other than the anchor's are splits.
    touched = set(old_ids) | set(survivor_of.values())
    for rid, (anchor_key, groups) in plans.items():
        home = survivor_of.get(anchor_key, rid)
        for key, mids in groups.items():
            if key is None:
                conn.execute("update mention set recording_id = null, link_status = null, link_method = null,"
                             " link_confidence = null where id = any(%s)", (mids,))
                continue
            target = survivor_of.get(key) or _get_or_create(conn, key_objects[key])
            conn.execute("update mention set recording_id = %s where id = any(%s)", (target, mids))
            touched.add(target)
            if key != anchor_key and target != home:
                conn.execute("insert into recording_split (from_id, to_id, run_note) values (%s, %s, %s)"
                             " on conflict do nothing", (home, target, f"normalizer {version}"))
                result["split"] += 1
                _note(result, f"split recording {home}: mentions with key {key} moved to {target}")

    # Mentions that had no recording and now have a key get one (rejected ones stay unlinked).
    for m in stale:
        k = keys[m["id"]]
        if m["recording_id"] is None and k.linkable and m["link_status"] != "rejected":
            target = _get_or_create(conn, k)
            conn.execute("update mention set recording_id = %s where id = %s", (target, m["id"]))
            touched.add(target)

    by_source = defaultdict(set)
    for m in stale:
        by_source[m["source_id"]].add(m["external_id"])
    for source_id, external_ids in by_source.items():
        touched |= apply_decisions(conn, source_id, sorted(external_ids))
    existing = {r["id"] for r in conn.execute("select id from recording where id = any(%s)", (sorted(touched),))}
    relink_recordings(conn, existing)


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
    result = {"renormalised": 0, "merged": 0, "split": 0, "batches": 0, "notes": []}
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


if __name__ == "__main__":
    main()

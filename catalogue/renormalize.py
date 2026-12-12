"""Re-normalise mentions after a normalize_matrix change (data model design, section 8).

Recordings whose mentions now share a key are merged (lowest ID survives, the
others redirect to it). When the mentions of one recording get different keys,
the group holding the anchor keeps the ID and the others move to their own
recording, with a "see also" row in recording_split. No ID stops resolving.

Usage: python -m catalogue.renormalize   (uses CATALOGUE_DATABASE_URL)
"""

from collections import defaultdict

from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.importers.flow import apply_decisions, relink_recordings
from catalogue.linking import LinkInput, choose_anchor
from catalogue.labels import default_registry
from catalogue.matrix import MatrixKey, normalize_matrix
from catalogue.matrix_keys import matrix_normalizer_version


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


def renormalize(conn, normalize=normalize_matrix, version: str | None = None) -> dict:
    version = version or matrix_normalizer_version(default_registry())
    result = {"renormalised": 0, "merged": 0, "split": 0, "notes": []}
    stale = conn.execute(
        "select m.id, m.recording_id, m.matrix_raw, m.label, m.link_status, r.source_id, r.external_id"
        " from mention m join source_record r on r.id = m.source_record_id"
        " where m.normalizer_version <> %s", (version,)).fetchall()
    if not stale:
        return result
    keys = {m["id"]: normalize(m["label"], m["matrix_raw"]) for m in stale}
    with conn.cursor() as cur:
        cur.executemany("update mention set normalizer_version = %s, take = %s, matrix_uncertain = %s where id = %s",
                        [(version, k.take, k.uncertain, mid) for mid, k in keys.items()])
    result["renormalised"] = len(stale)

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
            result["notes"].append(f"merged recording {loser} into {survivor} ({key})")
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
                result["notes"].append(f"split recording {home}: mentions with key {key} moved to {target}")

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
    conn.execute("insert into import_run (source_id, finished_at, status, n_changed, note)"
                 " values (null, now(), 'done', %s, %s)",
                 (result["renormalised"], "\n".join([f"re-normalised to {version}"] + result["notes"])))
    conn.commit()
    return result


def main() -> None:
    with connect() as conn, pipeline_lock(conn):
        result = renormalize(conn)
        refresh_figures(conn)
    print({k: v for k, v in result.items() if k != "notes"})
    for note in result["notes"]:
        print(note)


if __name__ == "__main__":
    main()

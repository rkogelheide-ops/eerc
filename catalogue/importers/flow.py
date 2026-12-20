"""Shared import flow (data model design, sections 7 and 8).

run_import() writes the records of one source, re-derives changed ones,
withdraws missing ones after a complete run and links every affected
recording again. Hand-made decisions (link_decision) are re-applied each time.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import islice

from psycopg.types.json import Jsonb

from catalogue.catalog import catalog_normalizer_version, is_gramophone_catalog_shape, normalize_catalog
from catalogue.importers.model import IssueData, MentionData, SourceRecord
from catalogue.labels import Registry, default_registry, sync_labels
from catalogue.linking import LinkInput, evaluate_recording
from catalogue.matrix import MatrixKey
from catalogue.matrix_keys import derive_key, is_catalog_number, matrix_normalizer_version, matrix_scope
from catalogue.roles import role_category, role_term

RELINK_CHUNK = 5000


@dataclass
class RunStats:
    run_id: int
    n_new: int = 0
    n_changed: int = 0
    n_unchanged: int = 0
    n_withdrawn: int = 0
    recordings: set[int] = field(default_factory=set)   # every recording relinked by the run
    # Every source record whose mentions the run derived again (new or changed), also
    # mentions without a recording: their credits were re-created without links.
    source_records: set[int] = field(default_factory=set)


@dataclass
class _Pending:
    """A mention ready to insert, with its normalised key."""
    source_record_id: int
    external_id: str
    data: MentionData
    key: MatrixKey
    variants: list[str] = field(default_factory=list)


def payload_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _batches(items: Iterable, size: int):
    it = iter(items)
    while batch := list(islice(it, size)):
        yield batch


def _source_id(conn, code: str) -> int:
    row = conn.execute("select id from source where code = %s", (code,)).fetchone()
    if row is None:
        raise ValueError(f"unknown source {code!r}")
    return row["id"]


def _recordings_of(conn, record_ids: list[int]) -> set[int]:
    if not record_ids:
        return set()
    rows = conn.execute("select distinct recording_id from mention where source_record_id = any(%s)"
                        " and recording_id is not null", (record_ids,))
    return {r["recording_id"] for r in rows}


def _merge_equal_keys(pending: list[_Pending]) -> list[_Pending]:
    """Within one record, mentions with the same parsed key become one (later raws -> variants).

    A raw value repeated in one record (e.g. twice in DNB 028) is kept once.
    """
    out, by_key, raws = [], {}, set()
    for p in pending:
        # an empty raw (Discogs side without a matrix) is told apart by side
        raw_key = (p.data.matrix_raw, p.data.side) if p.data.matrix_raw == "" else p.data.matrix_raw
        if raw_key in raws:
            continue
        raws.add(raw_key)
        if p.key.linkable:
            first = by_key.get(p.key.key)
            if first is not None:
                first.variants.append(p.data.matrix_raw)
                first.variants.extend(p.data.matrix_variants)
                continue
            by_key[p.key.key] = p
        out.append(p)
    return out


def mention_key(registry: Registry, d: MentionData) -> MatrixKey:
    """The matrix key of a derived mention (catalogue.matrix_keys.derive_key)."""
    return derive_key(d.matrix_raw, label=d.label, catalog_no=d.catalog_no,
                      match=registry.resolve(d.label, d.discogs_label_id), variants=d.matrix_variants)


def derive_pending(importer, record_id: int, external_id: str, payload: dict,
                   registry: Registry | None = None) -> list[_Pending]:
    """The mentions of one record as the import would insert them."""
    registry = registry or default_registry()
    return _merge_equal_keys([_Pending(record_id, external_id, d, mention_key(registry, d))
                              for d in importer.derive(payload)])


def issues_of(importer, payload: dict) -> list[IssueData]:
    """The label/catalogue-number pairs a record states: the importer's issues() if it has
    one, else the distinct (label, catalog_no) pairs of its mentions."""
    if hasattr(importer, "issues"):
        return importer.issues(payload)
    out, seen = [], set()
    for m in importer.derive(payload):
        pair = (m.label, m.catalog_no)
        if pair not in seen and pair != (None, None):
            seen.add(pair)
            out.append(IssueData(m.label, m.catalog_no))
    return out


def matrix_field_issues(registry: Registry, mentions: Sequence[MentionData]) -> list[IssueData]:
    """Gramophone catalogue numbers that sources put in the matrix field ("4-32247" on a disc
    numbered "U 3"): one issue of kind "matrix_field" per label and value. derive_key does not
    read them as matrices (#131); kept as catalogue numbers, they find the disc (search, gate,
    disc candidates). The disc merge reads only kind "disc", so they never merge discs: a single-sided
    original ("4-32247") and its double-sided coupling ("U 3") are different discs.
    A value that is the record's own catalogue number is left out: the record states it."""
    out, seen = [], set()
    for d in mentions:
        match = registry.resolve(d.label, d.discogs_label_id)
        if matrix_scope(match, d.label)[0] != "gramophone":
            continue
        for value in (d.matrix_raw, *d.matrix_variants):
            for candidate in [value, *value.split()] if value else []:
                if (is_gramophone_catalog_shape(candidate) and not is_catalog_number(candidate, d.catalog_no)
                        and (d.label, candidate) not in seen):
                    seen.add((d.label, candidate))
                    out.append(IssueData(d.label, candidate, kind="matrix_field", discogs_label_id=d.discogs_label_id))
                    break
    return out


def issue_rows(registry: Registry, record_id: int, issues: list[IssueData]) -> list[tuple]:
    """record_issue rows of one record: one per key, one without key if there is none."""
    version = catalog_normalizer_version(registry)
    rows, position = [], 0
    for issue in issues:
        match = registry.resolve(issue.label_raw, issue.discogs_label_id)
        keys = normalize_catalog(match, issue.catalog_raw)
        for k in keys or [None]:
            rows.append((
                record_id, position, issue.label_raw, issue.catalog_raw, match.label_id, match.parent_id,
                match.family, k.key if k else None, k.body if k else None,
                issue.kind if issue.kind == "matrix_field" or not k else k.kind, (k.qualifier or None) if k else None,
                k.uncertain if k else False, version))
            position += 1
    return rows


def write_issues(conn, registry: Registry, rows: list[tuple[int, list[IssueData]]]) -> None:
    """Replace the record_issue rows of these records and mark them with the current version.
    The label rows must exist (sync_labels). Does not commit."""
    if not rows:
        return
    ids = [rid for rid, _ in rows]
    conn.execute("delete from record_issue where source_record_id = any(%s)", (ids,))
    params = [row for rid, issues in rows for row in issue_rows(registry, rid, issues)]
    if params:
        with conn.cursor() as cur:
            cur.executemany(
                "insert into record_issue (source_record_id, position, label_raw, catalog_raw, label_id,"
                " parent_label_id, family, catalog_key, catalog_body, kind, qualifier, uncertain,"
                " normalizer_version) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", params)
    conn.execute("update source_record set issues_version = %s where id = any(%s)",
                 (catalog_normalizer_version(registry), ids))


def _get_recordings(conn, keys: dict[str, MatrixKey]) -> dict[str, int]:
    if not keys:
        return {}
    with conn.cursor() as cur:
        cur.executemany(
            "insert into recording (matrix_key, family, prefix, number, suffix) values (%s, %s, %s, %s, %s)"
            " on conflict (matrix_key) do nothing",
            [(k.key, k.family, k.prefix, k.number, k.suffix) for k in keys.values()])
    rows = conn.execute("select id, matrix_key from recording where matrix_key = any(%s)", (list(keys),))
    return {r["matrix_key"]: r["id"] for r in rows}


def _insert_mentions(conn, pending: list[_Pending], recordings: dict[str, int], version: str,
                     linked: dict[int, int] | None = None) -> list[int]:
    """Insert the mentions; one whose key row is merged into another recording (linked:
    row -> into_id, see merge_recordings.linked_target) goes on into_id and keeps its own row."""
    linked = linked or {}
    params = []
    for p in pending:
        d, k = p.data, p.key
        own = recordings.get(k.key) if k.linkable else None
        params.append((
            p.source_record_id, d.matrix_raw, list(d.matrix_variants) + p.variants, d.side, d.label,
            d.catalog_no, k.take, k.uncertain, version, d.title, d.date_text,
            d.year_from, d.year_to, d.catalog_url, linked.get(own, own), own if own in linked else None, d.side_uncertain,
            d.recording_place,
        ))
    ids = []
    with conn.cursor() as cur:
        cur.executemany(
            "insert into mention (source_record_id, matrix_raw, matrix_variants, side, label, catalog_no,"
            " take, matrix_uncertain, normalizer_version, title, date_text, year_from, year_to,"
            " catalog_url, recording_id, own_recording_id, side_uncertain, recording_place)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
            " returning id", params, returning=True)
        while True:
            ids.append(cur.fetchone()["id"])
            if not cur.nextset():
                break
    return ids


def person_rows(p: _Pending, mention_id: int) -> list[tuple]:
    """The mention_person rows of one mention as derived: (mention_id, position, name_as_credited,
    role, authority_hints, role_category, role_term, source_text)."""
    return [(mention_id, pos, pc.name_as_credited, pc.role, list(pc.authority_hints),
             pc.role_category or role_category(pc.role), pc.role_term or role_term(pc.role), pc.source_text)
            for pos, pc in enumerate(p.data.persons)]


def insert_persons(conn, pending: list[_Pending], mention_ids: list[int]) -> None:
    persons = [row for p, mid in zip(pending, mention_ids) for row in person_rows(p, mid)]
    if persons:
        with conn.cursor() as cur:
            cur.executemany("insert into mention_person (mention_id, position, name_as_credited, role,"
                            " authority_hints, role_category, role_term, source_text)"
                            " values (%s, %s, %s, %s, %s, %s, %s, %s)", persons)


def insert_details(conn, pending: list[_Pending], mention_ids: list[int]) -> None:
    copies = [(mid, c.institution, c.rism_siglum, c.shelfmark, c.digitised, c.listen_url, c.access_note)
              for p, mid in zip(pending, mention_ids) for c in p.data.copies]
    if copies:
        with conn.cursor() as cur:
            cur.executemany("insert into copy (mention_id, institution, rism_siglum, shelfmark, digitised,"
                            " listen_url, access_note) values (%s, %s, %s, %s, %s, %s, %s)", copies)
    insert_persons(conn, pending, mention_ids)


def apply_decisions(conn, source_id: int, external_ids: list[str]) -> set[int]:
    """Re-apply hand decisions to the mentions of these records; returns touched recordings.

    A decision names a recording row. When that row is merged into another recording
    (recording_link), the mention goes on into_id with own_recording_id = the decided row,
    so it follows the merge and comes back to the row with an undo."""
    if not external_ids:
        return set()
    from catalogue.merge_recordings import linked_target   # merge_recordings imports this module

    # Decisions are keyed by matrix_raw: on a record with several mentions with matrix_raw = '' (Discogs sides without a matrix, #77) a decision applies to all of them.
    rows = conn.execute(
        "select d.external_id, d.matrix_raw, d.recording_id, d.status, m.id mention_id,"
        " m.recording_id current, coalesce(m.own_recording_id, m.recording_id) own from link_decision d"
        " join source_record r on r.source_id = d.source_id and r.external_id = d.external_id"
        " join mention m on m.source_record_id = r.id and m.matrix_raw = d.matrix_raw"
        " where d.source_id = %s and d.external_id = any(%s)", (source_id, external_ids)).fetchall()
    linked = linked_target(conn, (r["recording_id"] for r in rows if r["status"] == "confirmed"))
    touched = set()
    by_mention = defaultdict(list)
    for r in rows:
        by_mention[r["mention_id"]].append(r)
    for mention_id, decisions in by_mention.items():
        current, own = decisions[0]["current"], decisions[0]["own"]
        confirmed = [d for d in decisions if d["status"] == "confirmed"]
        if current is not None:
            touched.add(current)
        if confirmed:
            decided = min(d["recording_id"] for d in confirmed)
            target = linked.get(decided, decided)
            conn.execute("update mention set recording_id = %s, own_recording_id = %s where id = %s",
                         (target, decided if decided in linked else None, mention_id))
            touched.add(target)
        elif any(d["status"] == "rejected" and d["recording_id"] in (current, own) for d in decisions):
            conn.execute("update mention set recording_id = null, own_recording_id = null, link_status = 'rejected',"
                         " link_method = 'manual', link_confidence = null where id = %s", (mention_id,))
    return touched


def _same_link(stored: tuple, res) -> bool:
    """Whether a stored (status, method, confidence) equals an evaluation result
    (confidence is numeric(3,2) in the database)."""
    status, method, confidence = stored
    if (status, method) != (res.status, res.method):
        return False
    if confidence is None or res.confidence is None:
        return confidence is None and res.confidence is None
    return round(float(confidence), 2) == round(float(res.confidence), 2)


def relink_recordings(conn, recording_ids: set[int]) -> None:
    """Evaluate all mentions of these recordings again and store their link status."""
    ids = sorted(recording_ids)
    for start in range(0, len(ids), RELINK_CHUNK):
        chunk = ids[start:start + RELINK_CHUNK]
        # Decisions are keyed by matrix_raw: on a record with several mentions with matrix_raw = '' (Discogs sides without a matrix, #77) a decision applies to all of them.
        rows = conn.execute(
            "select m.id, m.recording_id, m.source_record_id, r.source_id, s.kind = 'holding' holding, m.title,"
            " m.matrix_uncertain, r.withdrawn_at is not null withdrawn,"
            " m.link_status, m.link_method, m.link_confidence,"
            " exists (select 1 from link_decision d where d.source_id = r.source_id"
            "   and d.external_id = r.external_id and d.matrix_raw = m.matrix_raw"
            "   and d.recording_id = coalesce(m.own_recording_id, m.recording_id) and d.status = 'confirmed')"
            " hand_confirmed"
            " from mention m join source_record r on r.id = m.source_record_id"
            " join source s on s.id = r.source_id where m.recording_id = any(%s)", (chunk,)).fetchall()
        groups = defaultdict(list)
        stored = {r["id"]: (r["link_status"], r["link_method"], r["link_confidence"]) for r in rows}
        for r in rows:
            groups[r["recording_id"]].append(LinkInput(
                r["id"], r["source_record_id"], r["source_id"], r["holding"], r["title"], r["matrix_uncertain"],
                r["withdrawn"], r["hand_confirmed"]))
        updates = []
        for mentions in groups.values():
            for mid, res in evaluate_recording(mentions).items():
                if not _same_link(stored[mid], res):
                    updates.append((mid, res.status, res.method, res.confidence))
        if updates:
            # Only changed rows, in one set-based statement (re-keying touches ~1 M mentions).
            conn.execute("update mention m set link_status = u.status, link_method = u.method,"
                         " link_confidence = u.confidence"
                         " from unnest(%s::bigint[], %s::text[], %s::text[], %s::numeric[])"
                         " u(id, status, method, confidence) where m.id = u.id",
                         tuple(list(col) for col in zip(*updates)))


def run_import(conn, importer, records: Iterable[SourceRecord], complete: bool,
               batch_size: int = 1000) -> RunStats:
    source_id = _source_id(conn, importer.SOURCE_CODE)
    run_id = conn.execute("insert into import_run (source_id) values (%s) returning id",
                          (source_id,)).fetchone()["id"]
    # The issue rows reference label ids from labels.csv: mirror the file first.
    registry = default_registry()
    sync_labels(conn, registry)
    conn.commit()
    stats = RunStats(run_id)
    try:
        known = {r["external_id"]: r for r in conn.execute(
            "select id, external_id, payload_hash, withdrawn_at from source_record where source_id = %s",
            (source_id,))}
        seen: set[str] = set()
        affected: set[int] = set()
        for batch in _batches(records, batch_size):
            # Link in the batch's own transaction, so a later failure leaves
            # every committed batch fully linked.
            batch_recordings = _import_batch(conn, importer, source_id, run_id, batch, known, seen, stats,
                                             registry)
            stats.recordings |= batch_recordings
            relink_recordings(conn, batch_recordings)
            conn.commit()
        if complete:
            gone = [r["id"] for r in conn.execute(
                "update source_record set withdrawn_at = now() where source_id = %s"
                " and withdrawn_at is null and last_run_id is distinct from %s returning id",
                (source_id, run_id))]
            stats.n_withdrawn = len(gone)
            affected |= _recordings_of(conn, gone)
        stats.recordings |= affected
        relink_recordings(conn, affected)
        conn.execute(
            "update import_run set finished_at = now(), status = 'done', n_new = %s, n_changed = %s,"
            " n_unchanged = %s, n_withdrawn = %s where id = %s",
            (stats.n_new, stats.n_changed, stats.n_unchanged, stats.n_withdrawn, run_id))
        conn.commit()
    except BaseException:
        conn.rollback()
        conn.execute("update import_run set finished_at = now(), status = 'failed' where id = %s", (run_id,))
        conn.commit()
        raise
    return stats


def _import_batch(conn, importer, source_id, run_id, batch, known, seen, stats, registry: Registry) -> set[int]:
    affected: set[int] = set()
    to_derive: list[tuple[int, SourceRecord]] = []
    unchanged, revived, changed, new = [], [], [], []
    # record_title is optional in the importer contract; without it the title stays empty.
    title_of = getattr(importer, "record_title", lambda payload: None)
    for rec in batch:
        if rec.external_id in seen:
            continue
        seen.add(rec.external_id)
        h = payload_hash(rec.payload)
        old = known.get(rec.external_id)
        if old is None:
            new.append((rec, h))
        elif old["payload_hash"] == h:
            unchanged.append(old["id"])
            if old["withdrawn_at"] is not None:
                revived.append(old["id"])
        else:
            changed.append((old["id"], rec, h))

    if unchanged:
        conn.execute("update source_record set last_seen_at = now(), last_run_id = %s, withdrawn_at = null"
                     " where id = any(%s)", (run_id, unchanged))
        affected |= _recordings_of(conn, revived)
        stats.n_unchanged += len(unchanged)
    if changed:
        ids = [cid for cid, _, _ in changed]
        affected |= _recordings_of(conn, ids)
        conn.execute("delete from mention where source_record_id = any(%s)", (ids,))
        with conn.cursor() as cur:
            # The record keeps its id and therefore its disc; only the title follows the payload.
            cur.executemany("update source_record set payload = %s, payload_hash = %s, title = %s,"
                            " last_seen_at = now(), last_run_id = %s, withdrawn_at = null where id = %s",
                            [(Jsonb(rec.payload), h, title_of(rec.payload), run_id, cid)
                             for cid, rec, h in changed])
        to_derive += [(cid, rec) for cid, rec, _ in changed]
        stats.n_changed += len(changed)
    if new:
        with conn.cursor() as cur:
            # disc_id is set by the trigger source_record_disc_insert (one new disc per record).
            cur.executemany("insert into source_record (source_id, external_id, payload, payload_hash,"
                            " title, last_run_id) values (%s, %s, %s, %s, %s, %s) returning id",
                            [(source_id, rec.external_id, Jsonb(rec.payload), h, title_of(rec.payload), run_id)
                             for rec, h in new],
                            returning=True)
            for rec, h in new:
                rid = cur.fetchone()["id"]
                known[rec.external_id] = {"id": rid, "payload_hash": h, "withdrawn_at": None}
                to_derive.append((rid, rec))
                cur.nextset()
        stats.n_new += len(new)

    stats.source_records.update(rid for rid, _ in to_derive)
    pending: list[_Pending] = []
    for rid, rec in to_derive:
        pending += derive_pending(importer, rid, rec.external_id, rec.payload, registry)
    if pending:
        keys = {p.key.key: p.key for p in pending if p.key.linkable}
        from catalogue.merge_recordings import linked_target   # merge_recordings imports this module
        recordings = _get_recordings(conn, keys)
        linked = linked_target(conn, recordings.values())
        mention_ids = _insert_mentions(conn, pending, recordings, matrix_normalizer_version(registry), linked)
        insert_details(conn, pending, mention_ids)
        affected |= {linked.get(rid, rid) for rid in recordings.values()}
    by_record = defaultdict(list)
    for p in pending:
        by_record[p.source_record_id].append(p.data)
    write_issues(conn, registry, [(rid, issues_of(importer, rec.payload) + matrix_field_issues(registry, by_record[rid]))
                                  for rid, rec in to_derive])
    affected |= apply_decisions(conn, source_id, [rec.external_id for _, rec in to_derive])
    return affected

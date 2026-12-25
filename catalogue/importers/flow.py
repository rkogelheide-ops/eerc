"""Derivation helpers of the former import flow (stage A, the keys report, stage B4).

Moved to catalogue/importers/derive.py and rebuild/stage_b_merges.py next (#236).
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from catalogue.catalog import catalog_normalizer_version, is_gramophone_catalog_shape, normalize_catalog
from catalogue.importers.model import IssueData, MentionData
from catalogue.labels import Registry, default_registry
from catalogue.linking import LinkInput, evaluate_recording
from catalogue.matrix import MatrixKey
from catalogue.matrix_keys import derive_key, is_catalog_number, matrix_scope
from catalogue.roles import role_category, role_term

RELINK_CHUNK = 5000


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


def person_rows(p: _Pending, mention_id: int) -> list[tuple]:
    """The mention_person rows of one mention as derived: (mention_id, position, name_as_credited,
    role, authority_hints, role_category, role_term, source_text)."""
    return [(mention_id, pos, pc.name_as_credited, pc.role, list(pc.authority_hints),
             pc.role_category or role_category(pc.role), pc.role_term or role_term(pc.role), pc.source_text)
            for pos, pc in enumerate(p.data.persons)]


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
        rows = conn.execute(
            "select m.id, m.recording_id, m.source_record_id, r.source_id, s.kind = 'holding' holding, m.title,"
            " m.matrix_uncertain, r.withdrawn_at is not null withdrawn,"
            " m.link_status, m.link_method, m.link_confidence"
            " from mention m join source_record r on r.id = m.source_record_id"
            " join source s on s.id = r.source_id where m.recording_id = any(%s)", (chunk,)).fetchall()
        groups = defaultdict(list)
        stored = {r["id"]: (r["link_status"], r["link_method"], r["link_confidence"]) for r in rows}
        for r in rows:
            groups[r["recording_id"]].append(LinkInput(
                r["id"], r["source_record_id"], r["source_id"], r["holding"], r["title"], r["matrix_uncertain"],
                r["withdrawn"]))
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

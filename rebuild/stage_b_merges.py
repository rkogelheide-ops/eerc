"""Stage B4: recordings with the same matrix in different label families, merged once.

Candidate pairs and their evidence come from today's set-based queries
(recording_evidence.candidate_pairs and pair_evidence), the groups from today's
plan_groups. A build starts without links, so there is nothing to undo or diff: every
member other than its group's target moves its mentions to the target in one statement
(own_recording_id keeps the original, as the website expects), and the link and redirect
rows are written once. The merged recordings' links are evaluated again, as the old incremental
merge job (removed in #236) did after each batch.
"""

import json
import logging
from collections import defaultdict

from catalogue.linking import LinkInput, evaluate_recording
from catalogue.recording_evidence import (EVIDENCE_BATCH, candidate_pairs, classify, desired_links, pair_evidence,
                                          plan_groups)

log = logging.getLogger(__name__)

RELINK_CHUNK = 5000


def _links(groups) -> list[tuple[int, int, dict]]:
    return sorted(((f, into, ev) for f, (into, ev) in desired_links(groups).items()), key=lambda x: x[:2])


def merge_links(strong, mention_counts: dict[int, int]) -> list[tuple[int, int, dict]]:
    """(from_id, into_id, evidence) for every member of a merged group other than its target."""
    return _links(plan_groups(strong, mention_counts)[0])


def run_recording_merges(conn) -> dict[str, int]:
    """Merge on strong evidence; returns counts."""
    pairs = candidate_pairs(conn)
    strong, weak = [], 0
    for start in range(0, len(pairs), EVIDENCE_BATCH):
        for e in pair_evidence(conn, pairs[start:start + EVIDENCE_BATCH]):
            kind = classify(e)
            if kind == "strong":
                strong.append(e)
            elif kind == "weak":
                weak += 1
    keys = sorted({k for p in strong for k in (p.a, p.b)})
    # A build has no earlier merges: a key's mentions are those on it.
    counts = {r["recording_id"]: r["n"] for r in conn.execute(
        "select recording_id, count(*) n from mention where recording_id = any(%s) group by 1", (keys,))}
    groups, held_back = plan_groups(strong, counts)
    links = _links(groups)
    froms, intos = [f for f, _, _ in links], [i for _, i, _ in links]
    moved = 0
    if links:
        moved = conn.execute("update mention m set recording_id = u.into_id, own_recording_id = u.from_id"
                             " from unnest(%s::bigint[], %s::bigint[]) u(from_id, into_id)"
                             " where m.recording_id = u.from_id", (froms, intos)).rowcount
        conn.execute("insert into recording_link (from_id, into_id, origin, evidence)"
                     " select u.f, u.i, 'evidence', u.e from unnest(%s::bigint[], %s::bigint[], %s::jsonb[]) u(f, i, e)",
                     (froms, intos, [json.dumps(e, sort_keys=True) for _, _, e in links]))
        conn.execute("insert into recording_redirect (old_id, new_id) select * from unnest(%s::bigint[], %s::bigint[])",
                     (froms, intos))
        relink_recordings(conn, set(intos))
    result = {"pairs": len(pairs), "strong": len(strong), "weak": weak, "groups": len(groups),
              "held_back": len(held_back), "merged": len(links), "moved_mentions": moved}
    log.info("B4: %s", result)
    return result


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

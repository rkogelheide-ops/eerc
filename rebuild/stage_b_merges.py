"""Stage B4: recordings with the same matrix in different label families, merged once.

Candidate pairs and their evidence come from today's set-based queries
(recording_evidence.candidate_pairs and pair_evidence), the groups from today's
plan_groups. A build starts without links, so there is nothing to undo or diff: every
member other than its group's target moves its mentions to the target in one statement
(own_recording_id keeps the original, as the website expects), and the link and redirect
rows are written once. The merged recordings' links are evaluated again, as today's job
does after each batch.
"""

import json
import logging

from catalogue.importers.flow import relink_recordings
from catalogue.recording_evidence import (EVIDENCE_BATCH, candidate_pairs, classify, desired_links, pair_evidence,
                                          plan_groups)

log = logging.getLogger(__name__)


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

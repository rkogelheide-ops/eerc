"""Stage B5: discs, worked out once and written once.

The disc candidates for the report come from today's disc_candidates.build (one global
rebuild of the table already). The grouping is today's disc_merge.plan, read-only and in
memory: side groups (DNB 777 links, SLUB shelfmarks), then copies across sources, then
assign_discs. In a build every record still has the disc stage A gave it, so there is
nothing to return or diff: the records whose disc changes move in one statement, and every
disc left without records gets one redirect to the disc its record moved to.
"""

import logging
from collections import Counter

from catalogue import disc_candidates
from catalogue.disc_merge import MOVE_SQL, plan

log = logging.getLogger(__name__)


def run_discs(conn) -> dict[str, int]:
    """Disc candidates, disc groups and redirects; returns counts."""
    candidates = disc_candidates.build(conn)
    p = plan(conn)
    moves = [(r, p.desired[r], s.disc) for r, s in sorted(p.sides.items()) if p.desired[r] != s.disc]
    if moves:
        conn.execute(MOVE_SQL, ([m[0] for m in moves], [m[1] for m in moves], [m[2] for m in moves]))
    in_use = set(p.desired.values())
    # a record's own disc that no record keeps redirects to the disc that record moved to
    redirects = sorted({own: want for _, want, own in moves if own not in in_use}.items())
    if redirects:
        conn.execute("insert into disc_redirect (old_id, new_id) select * from unnest(%s::bigint[], %s::bigint[])",
                     ([o for o, _ in redirects], [n for _, n in redirects]))
    result = {"candidates": candidates["pairs"], "records": len(p.sides), "moved": len(moves),
              "groups": len(p.groups), "redirects": len(redirects),
              **{f"groups_{k}": v for k, v in Counter(len(g) for g in p.groups).items()}}
    log.info("B5: %s", result)
    return result

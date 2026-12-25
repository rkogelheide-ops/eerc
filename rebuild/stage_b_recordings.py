"""Stage B1: the link status of every mention on a recording, in one pass.

Stage A already gave every mention with a matrix value its recording, also values the rules
cannot parse (their raw key, as the old incremental import did since 2026-12-04), so there is nothing
left for link_unparsed. One ordered read of the linked mentions runs today's
evaluate_recording per recording; the results go to the mentions with one COPY into a
temporary table and one update. No diff against stored links: a build starts empty.
"""

import logging
import time
from itertools import groupby

from catalogue.linking import LinkInput, evaluate_recording
from catalogue.progress import Progress

log = logging.getLogger(__name__)

READ_SQL = """
select m.id, m.recording_id, m.source_record_id, r.source_id, s.kind = 'holding' holding, m.title,
       m.matrix_uncertain, r.withdrawn_at is not null withdrawn
from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
where m.recording_id is not null
order by m.recording_id, m.id
"""


def run_recordings(conn) -> dict[str, int]:
    """Evaluate every recording's mentions and store their links; returns counts."""
    conn.execute("create temporary table _links (id bigint, status text, method text, confidence numeric)"
                 " on commit drop")
    results, recordings = [], 0
    total = conn.execute("select count(distinct recording_id) n from mention where recording_id is not null"
                         ).fetchone()["n"]
    progress = Progress("B1 recordings", total, logger=log)
    with conn.cursor(name="b1_read") as read:
        read.execute(READ_SQL)
        for _, rows in groupby(read, key=lambda r: r["recording_id"]):
            inputs = [LinkInput(r["id"], r["source_record_id"], r["source_id"], r["holding"], r["title"],
                                r["matrix_uncertain"], r["withdrawn"]) for r in rows]
            results += [(mid, res.status, res.method, res.confidence)
                        for mid, res in evaluate_recording(inputs).items()]
            recordings += 1
            progress.advance()
    log.info("%s", progress.line())
    # one operation at a time per connection: the read is finished before the COPY starts
    with conn.cursor() as write, write.copy("copy _links (id, status, method, confidence) from stdin") as copy:
        for row in results:
            copy.write_row(row)
    mentions = len(results)
    started = time.monotonic()
    conn.execute("update mention m set link_status = l.status, link_method = l.method,"
                 " link_confidence = l.confidence from _links l where m.id = l.id")
    log.info("B1 update: %.1f s", time.monotonic() - started)
    log.info("B1: %d recordings, %d mentions", recordings, mentions)
    return {"recordings": recordings, "mentions": mentions}

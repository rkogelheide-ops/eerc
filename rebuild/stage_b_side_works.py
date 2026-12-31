"""Stage B5d: the entries of one recording or disc side that name the same piece get the same work (#365, #381).

B3 picks the work of every entry alone; here the entries connected by a recording or a side of a joined
disc decide together (catalogue.works.recording_works; specs docs/superpowers/specs/
2026-12-26-recording-works-365.md and 2026-12-31-build-order-discs-381.md). It runs after the recording
merges of B4 and the disc sides of B5b: the groups are complete, and B3b, B3c and B4, which use work links
as evidence, never see a moved one.
"""

import logging
import time

from catalogue.works.recording_works import unite_works

log = logging.getLogger(__name__)


def run_side_works(conn) -> dict[str, int]:
    """The rule over every recording and side; returns the links moved, the rows changed and the works emptied."""
    started = time.monotonic()
    counts = unite_works(conn, commit=False)
    log.info("B5d: %s in %.0f s", counts, time.monotonic() - started)
    return {"links": counts["moves"], "changed": counts["changed"], "emptied": counts["emptied"]}

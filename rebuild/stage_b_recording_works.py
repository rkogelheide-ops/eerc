"""Stage B4b: the entries of one recording that name the same piece get the same work (#365).

B3 picks the work of every entry alone; here the recording decides (catalogue.works.recording_rule; spec
docs/superpowers/specs/2026-12-26-recording-works-365.md). It runs after the recording merges of B4: the
recordings are complete, and B3b, B3c and B4, which use work links as evidence, never see a moved one.
"""

import logging
import time

from catalogue.works.recording_works import unite_works

log = logging.getLogger(__name__)


def run_recording_works(conn) -> dict[str, int]:
    """The rule over every recording; returns the links moved, the rows changed and the works emptied."""
    started = time.monotonic()
    counts = unite_works(conn, commit=False)
    log.info("B4b: %s in %.0f s", counts, time.monotonic() - started)
    return {"links": counts["moves"], "changed": counts["changed"], "emptied": counts["emptied"]}

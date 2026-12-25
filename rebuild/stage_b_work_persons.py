"""Stage B3b: surname-only credits linked through the linked work's composer (rule W, #299).

A surname-only library credit in an authoring role links to the composer of the work that B3
linked to the same side, when that composer is the only person with the surname across the
side's counting work links (catalogue.work_composer_links; spec
docs/superpowers/specs/2026-12-25-surname-linking-299.md). It runs after B3, which writes the
work links, and needs nothing from B4. The name links of B2 are not changed: only credits that
are still unlinked are looked at.
"""

import logging
import time

from catalogue.work_composer_links import METHOD, link_by_work

log = logging.getLogger(__name__)


def run_work_persons(conn) -> dict[str, int]:
    """Rule W over every credit in scope; returns the links held, the rows changed and cleared."""
    started = time.monotonic()
    counts = link_by_work(conn, commit=False)
    log.info("B3b: %s in %.0f s", counts, time.monotonic() - started)
    return {"links": counts[METHOD], "changed": counts["changed"], "cleared": counts["cleared"]}

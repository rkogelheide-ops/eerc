"""Stage B3c: credits that are still open linked to the person who dominates their name (#364).

A credit without authority hints that neither the name links of B2 nor rule W of B3b could decide
links to the person who holds nearly all authority credits written the same way
(catalogue.dominant_name_links; spec docs/superpowers/specs/2026-12-26-dominant-name-linking-364.md).
It runs after B3b: the persons are merged, the more specific rules have decided, and the side's work
links can contradict. Nothing after it uses these links as merge evidence.
"""

import logging
import time

from catalogue.dominant_name_links import METHOD, link_by_dominance

log = logging.getLogger(__name__)


def run_dominant_names(conn) -> dict[str, int]:
    """The rule over every credit in scope; returns the links held, the rows changed and cleared."""
    started = time.monotonic()
    counts = link_by_dominance(conn, commit=False)
    log.info("B3c: %s in %.0f s", counts, time.monotonic() - started)
    return {"links": counts[METHOD], "changed": counts["changed"], "cleared": counts["cleared"]}

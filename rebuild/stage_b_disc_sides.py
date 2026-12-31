"""Stages B5b and B5c: which entries share a side of a joined disc, and the persons a copy credits (#381).

B5b stores the sides of every disc with several records in mention_disc_side. B5c links the credits that
every rule before left open to the person a copy credits by authority on the same side
(catalogue.disc_side_links; spec docs/superpowers/specs/2026-12-31-build-order-discs-381.md).
Both run after the discs of B5, so that no disc, recording or other link can rest on what a copy says.
"""

import logging
import time

from catalogue.disc_side_links import METHOD, link_by_side, write_sides

log = logging.getLogger(__name__)


def run_disc_sides(conn) -> dict[str, int]:
    """The sides of every joined disc; returns the sides, the entries on them and how they were found."""
    started = time.monotonic()
    counts = write_sides(conn)
    conn.execute("analyze mention_disc_side")
    log.info("B5b: %s in %.0f s", counts, time.monotonic() - started)
    return counts


def run_side_persons(conn) -> dict[str, int]:
    """The rule over every open credit on a side; returns the links held, the rows changed and cleared."""
    started = time.monotonic()
    counts = link_by_side(conn, commit=False)
    log.info("B5c: %s in %.0f s", counts, time.monotonic() - started)
    return {"links": counts[METHOD], "changed": counts["changed"], "cleared": counts["cleared"]}

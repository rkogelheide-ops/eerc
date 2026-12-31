"""Stage B2b: open library author credits linked through the title of their side (#380).

A credit without authority hints that the name links of B2 could not decide links to the person whom
the other sources credit for the same title and surname (catalogue.title_person_links; spec
docs/superpowers/specs/2026-12-31-title-person-linking-380.md).
It runs after all of B2, because it needs the merged persons and the IDs that "GND by name" adds at the
end of B2, and before B3, so that the works see the persons it finds.
"""

import logging
import time

from catalogue.title_person_links import METHOD, link_by_title

log = logging.getLogger(__name__)


def run_title_persons(conn) -> dict[str, int]:
    """The rule over every credit in scope; returns the links held, the rows changed and cleared."""
    started = time.monotonic()
    counts = link_by_title(conn, commit=False)
    log.info("B2b: %s in %.0f s", counts, time.monotonic() - started)
    return {"links": counts[METHOD], "changed": counts["changed"], "cleared": counts["cleared"]}

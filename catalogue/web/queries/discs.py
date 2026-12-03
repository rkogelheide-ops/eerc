"""Queries for the disc page (disc level v1: one source record per disc)."""

from catalogue.web.model import DiscPage
from catalogue.web.queries.recordings import load_statements


def get_disc(conn, disc_id: int) -> DiscPage | None:
    """The disc page; None if the disc does not exist or has no record of a publishable
    source (a closed source's disc must not reveal that it exists). Redirects: resolve_id."""
    row = conn.execute(
        "select count(*) filter (where r.withdrawn_at is null) public, count(*) n"
        " from source_record r join source s on s.id = r.source_id"
        " where s.publishable and r.disc_id = %s", (disc_id,)).fetchone()
    if row["n"] == 0:
        return None
    if row["public"] == 0:
        return DiscPage(id=disc_id, statements=(), withdrawn=True)
    return DiscPage(id=disc_id, statements=tuple(load_statements(conn, "r.disc_id = %s", (disc_id,))))


def disc_of_record(conn, source_code: str, external_id: str) -> int | None:
    """Disc of a record of a publishable source (withdrawn records included), else None."""
    row = conn.execute(
        "select r.disc_id from source_record r join source s on s.id = r.source_id"
        " where s.publishable and s.code = %s and r.external_id = %s",
        (source_code, external_id)).fetchone()
    return row["disc_id"] if row else None

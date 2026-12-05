"""Queries for the disc page (a disc holds one source record, or the side records of one physical disc)."""

from catalogue.web.model import PER_SIDE_SOURCES, SIDE_TITLE_SEPARATOR, DiscPage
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


def joined_titles(conn, disc_ids: list[int]) -> dict[int, str]:
    """Title of each disc that holds several public records of one per-side source (DNB, SLUB):
    the distinct record titles in side order, joined with SIDE_TITLE_SEPARATOR (the rule of DiscPage.title).
    Other discs are left out."""
    rows = conn.execute(
        "with first as ("
        # The first mention of each record in anchor order (ANCHOR_ORDER within one record), as DiscPage.title.
        "  select distinct on (r.id) r.disc_id, s.code, r.id record_id, m.catalog_no, m.matrix_raw, r.external_id,"
        "         coalesce(nullif(r.title, ''), nullif(m.title, '')) title"
        "  from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        "  where s.publishable and r.withdrawn_at is null and s.code = any(%s) and r.disc_id = any(%s)"
        "  order by r.id, (m.link_method = 'manual') desc nulls last, m.id),"
        " multi as (select disc_id from first group by disc_id, code having count(*) > 1)"
        " select disc_id, title from first where disc_id in (select disc_id from multi)"
        # collate "C": code point order, as Python's sorted()
        " order by disc_id, coalesce(catalog_no, '') collate \"C\", matrix_raw collate \"C\","
        " external_id collate \"C\"",
        (sorted(PER_SIDE_SOURCES), disc_ids)).fetchall()
    titles: dict[int, list[str]] = {}
    for row in rows:
        if row["title"] and row["title"] not in titles.setdefault(row["disc_id"], []):
            titles[row["disc_id"]].append(row["title"])
    return {disc_id: SIDE_TITLE_SEPARATOR.join(t) for disc_id, t in titles.items() if t}

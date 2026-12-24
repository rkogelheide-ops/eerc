"""Queries for the disc page (a disc holds one source record, or the side records of one physical disc)."""

from dataclasses import replace

from catalogue.web.model import PER_SIDE_SOURCES, SIDE_TITLE_SEPARATOR, DiscPage, YearEstimate
from catalogue.web.queries.common import PUBLIC_SQL
from catalogue.web.queries.recordings import ANCHOR_ORDER, load_statements
from catalogue.web.timing import timed


def estimates_by_disc(conn, disc_ids: list[int]) -> dict[int, YearEstimate]:
    """Per disc, the year estimate of its public records with the most neighbours (then the lowest
    record id), #227. Callers use it only for discs without an own year."""
    if not disc_ids:
        return {}
    rows = conn.execute(
        "select distinct on (r.disc_id) r.disc_id, e.year, e.neighbours, e.year_lo, e.year_hi,"
        " e.number_lo, e.number_hi"
        " from record_year_estimate e join source_record r on r.id = e.source_record_id"
        f" join source s on s.id = r.source_id where {PUBLIC_SQL} and r.disc_id = any(%s)"
        " order by r.disc_id, e.neighbours desc, r.id", (disc_ids,))
    return {row["disc_id"]: YearEstimate(row["year"], row["neighbours"], row["year_lo"], row["year_hi"],
                                         row["number_lo"], row["number_hi"]) for row in rows}


def recording_years_by_disc(conn, disc_ids: list[int],
                            mention_ids: list[int] | None = None) -> dict[int, tuple[int, int, str]]:
    """Per disc, the earliest recording year (#129, build step B7) of the recordings of its confirmed
    public mentions, only of mention_ids when given: (year_from, year_to, name of the source that
    gave it), ties by the anchor order. Callers use it only for discs without an own year."""
    if not disc_ids:
        return {}
    rows = conn.execute(
        "select distinct on (r.disc_id) r.disc_id, rec.year_from, rec.year_to, ys.name source_name"
        " from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " join recording rec on rec.id = m.recording_id"
        " join mention ym on ym.id = rec.year_mention_id join source_record yr on yr.id = ym.source_record_id"
        " join source ys on ys.id = yr.source_id"
        f" where {PUBLIC_SQL} and r.disc_id = any(%s) and m.link_status = 'confirmed' and rec.year_from is not null"
        " and (%s::bigint[] is null or m.id = any(%s))"
        f" order by r.disc_id, rec.year_from, rec.year_to, {ANCHOR_ORDER}", (disc_ids, mention_ids, mention_ids))
    return {row["disc_id"]: (row["year_from"], row["year_to"], row["source_name"]) for row in rows}


@timed("discs.get_disc")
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
    page = DiscPage(id=disc_id, statements=tuple(load_statements(conn, "r.disc_id = %s", (disc_id,), derived=True)))
    if page.year_from is None:
        page = replace(page, estimate=estimates_by_disc(conn, [disc_id]).get(disc_id))
    return page


@timed("discs.disc_of_record")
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

"""Public figures (statements, recordings, discs, copies per source and in total).

They need one pass over every mention and source record, which takes seconds to
minutes on the full data. The pipeline therefore stores a snapshot in public_figures
after each run (refresh_figures); the website reads the snapshot and computes the
figures live only while none exists yet.

The same refresh keeps the search figures (person_figures, work_figures) up to date.

Usage: python -m catalogue.figures   (uses CATALOGUE_DATABASE_URL)
"""

import logging
import time

log = logging.getLogger("catalogue.figures")

# Public statements: same rule as catalogue.web.queries.common.PUBLIC_SQL.
# Copies are counted per mention first so that a statement counts once.
FIGURES_SQL = (
    "select r.source_id, count(*) statements, count(distinct m.recording_id) recordings,"
    " count(distinct r.disc_id) discs,"
    " coalesce(sum(c.copies), 0) copies, coalesce(sum(c.digitised), 0) digitised,"
    " coalesce(sum(c.listenable), 0) listenable"
    " from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
    " left join (select mention_id, count(*) copies, count(*) filter (where digitised) digitised,"
    "   count(*) filter (where listen_url is not null and access_note is null) listenable"
    "   from copy group by mention_id) c on c.mention_id = m.id"
    " where s.publishable and r.withdrawn_at is null group by grouping sets ((r.source_id), ())"
)

COLUMNS = ("statements", "recordings", "discs", "copies", "digitised", "listenable")

# Search figures (#98): the counts the search orders persons and works by, one row per id
# with a count above 0. Same rules as the live counts in catalogue.web.queries.search._persons
# and catalogue.web.queries.works.search_works.
PUBLIC_MENTIONS = ("join mention m on m.id = {alias}.mention_id join source_record r on r.id = m.source_record_id"
                   " join source s on s.id = r.source_id where s.publishable and r.withdrawn_at is null")
# Placeholders ("unbekannter Urheber", #162) get no figure: no search hit, no pre-rendered page.
PERSON_FIGURES_SQL = (
    "select mp.person_id, count(distinct mp.mention_id) public_credits from mention_person mp "
    + PUBLIC_MENTIONS.format(alias="mp")
    + " and mp.person_id is not null"
    " and not exists (select 1 from person ph where ph.id = mp.person_id and ph.kind = 'placeholder')"
    " group by mp.person_id")
WORK_FIGURES_SQL = (
    "select mw.work_id, count(distinct r.disc_id) public_discs from mention_work mw "
    + PUBLIC_MENTIONS.format(alias="mw")
    + " and r.disc_id is not null and mw.status <> 'rejected' group by mw.work_id")
# (table, id column, count column, query)
SEARCH_FIGURES = (("person_figures", "person_id", "public_credits", PERSON_FIGURES_SQL),
                  ("work_figures", "work_id", "public_discs", WORK_FIGURES_SQL))
EMPTY = dict.fromkeys(COLUMNS, 0)


def _as_dict(rows) -> dict[int | None, dict]:
    return {row["source_id"]: {c: int(row[c]) for c in COLUMNS} for row in rows}


def compute_figures(conn) -> dict[int | None, dict]:
    """Figures computed live; key None holds the totals (present even without any statement)."""
    figures = _as_dict(conn.execute(FIGURES_SQL))
    figures.setdefault(None, dict(EMPTY))
    return figures


def stored_figures(conn) -> dict[int | None, dict] | None:
    """The stored snapshot, or None if the pipeline has not written one yet."""
    rows = conn.execute(f"select source_id, {', '.join(COLUMNS)} from public_figures").fetchall()
    return _as_dict(rows) if rows else None


def refresh_search_figures(conn) -> dict[str, int]:
    """Bring person_figures and work_figures up to date, writing only rows that changed.

    Returns the rows written per table (inserted + updated + deleted). Does not commit.
    """
    written = {}
    for table, key, count, query in SEARCH_FIGURES:
        started = time.monotonic()
        conn.execute(f"create temp table fresh_{table} on commit drop as {query}")
        upserted = conn.execute(
            f"insert into {table} ({key}, {count}) select {key}, {count} from fresh_{table}"
            f" on conflict ({key}) do update set {count} = excluded.{count}"
            f" where {table}.{count} is distinct from excluded.{count}").rowcount
        deleted = conn.execute(
            f"delete from {table} t where not exists (select 1 from fresh_{table} f where f.{key} = t.{key})").rowcount
        conn.execute(f"drop table fresh_{table}")
        written[table] = upserted + deleted
        log.info("%s: %d rows written (%.0f s)", table, written[table], time.monotonic() - started)
    return written


def refresh_figures(conn) -> dict[int | None, dict]:
    """Compute the figures and replace the snapshot; bring the search figures up to date (commits)."""
    figures = compute_figures(conn)
    conn.execute("delete from public_figures")
    with conn.cursor() as cur:
        cur.executemany(
            f"insert into public_figures (source_id, {', '.join(COLUMNS)})"
            f" values (%s, {', '.join(['%s'] * len(COLUMNS))})",
            [(source_id, *(values[c] for c in COLUMNS)) for source_id, values in figures.items()])
    refresh_search_figures(conn)
    conn.commit()
    return figures


def main() -> None:
    from catalogue.db import connect, pipeline_lock
    with connect() as conn, pipeline_lock(conn):
        print(refresh_figures(conn)[None])


if __name__ == "__main__":
    main()

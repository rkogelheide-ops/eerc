"""Public figures (statements, recordings, discs, copies per source and in total).

They need one pass over every mention and source record, which takes seconds to
minutes on the full data. The pipeline therefore stores a snapshot in public_figures
after each run (refresh_figures); the website reads the snapshot and computes the
figures live only while none exists yet.

Usage: python -m catalogue.figures   (uses CATALOGUE_DATABASE_URL)
"""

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


def refresh_figures(conn) -> dict[int | None, dict]:
    """Compute the figures and replace the snapshot (commits)."""
    figures = compute_figures(conn)
    conn.execute("delete from public_figures")
    with conn.cursor() as cur:
        cur.executemany(
            f"insert into public_figures (source_id, {', '.join(COLUMNS)})"
            f" values (%s, {', '.join(['%s'] * len(COLUMNS))})",
            [(source_id, *(values[c] for c in COLUMNS)) for source_id, values in figures.items()])
    conn.commit()
    return figures


def main() -> None:
    from catalogue.db import connect
    with connect() as conn:
        print(refresh_figures(conn)[None])


if __name__ == "__main__":
    main()

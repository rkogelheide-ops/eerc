"""Queries for the start and sources pages: per-source figures and catalogue totals.

The figures need one pass over every mention and source record (several GB on the full
data, see docs/catalogue-frontend-perf.md), so they are computed together in one
statement and cached in-process for an hour.
"""

import time

from catalogue.web.model import SourceInfo
from catalogue.web.queries.common import PUBLIC_SQL

CACHE_SECONDS = 3600
_cache: dict[str, tuple[float, object]] = {}


def clear_cache() -> None:
    _cache.clear()


def _cached(key: str, compute):
    hit = _cache.get(key)
    if hit is not None and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = compute()
    _cache[key] = (time.monotonic(), value)
    return value


# Public statements and their copies, per source and in total (the row with source_id
# null). Copies are counted per mention first so that a statement counts once.
FIGURES_SQL = (
    "select r.source_id, count(*) statements, count(distinct m.recording_id) recordings,"
    " coalesce(sum(c.copies), 0) copies, coalesce(sum(c.digitised), 0) digitised,"
    " coalesce(sum(c.listenable), 0) listenable"
    " from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
    " left join (select mention_id, count(*) copies, count(*) filter (where digitised) digitised,"
    "   count(*) filter (where listen_url is not null and access_note is null) listenable"
    "   from copy group by mention_id) c on c.mention_id = m.id"
    f" where {PUBLIC_SQL} group by grouping sets ((r.source_id), ())"
)


def _figures(conn) -> dict[int | None, dict]:
    """FIGURES_SQL rows by source id; key None holds the totals."""
    return _cached("figures", lambda: {row["source_id"]: row for row in conn.execute(FIGURES_SQL)})


def list_sources(conn) -> list[SourceInfo]:
    """Publishable sources in import order, with public statement and digitised-copy counts."""
    return _cached("sources", lambda: _list_sources(conn))


def _list_sources(conn) -> list[SourceInfo]:
    figures = _figures(conn)
    rows = conn.execute(
        "select s.id, s.code, s.name, s.kind, s.licence, s.attribution,"
        " (select max(i.finished_at)::date from import_run i"
        "   where i.source_id = s.id and i.status = 'done') last_import"
        " from source s where s.publishable order by s.id").fetchall()
    return [SourceInfo(code=r["code"], name=r["name"], kind=r["kind"], licence=r["licence"],
                       attribution=r["attribution"], last_import=r["last_import"],
                       n_statements=figures.get(r["id"], {}).get("statements", 0),
                       n_digitised=int(figures.get(r["id"], {}).get("digitised", 0)))
            for r in rows]


def catalogue_counts(conn) -> dict[str, int]:
    """Totals over public statements: recordings with at least one, statements, copies, listenable copies."""
    return _cached("counts", lambda: _catalogue_counts(conn))


def _catalogue_counts(conn) -> dict[str, int]:
    total = _figures(conn)[None]
    return {"recordings": total["recordings"], "statements": total["statements"],
            "copies": int(total["copies"]), "listenable": int(total["listenable"])}

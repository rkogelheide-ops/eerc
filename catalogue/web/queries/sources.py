"""Queries for the start and sources pages: per-source figures and catalogue totals.

The aggregates scan every mention, so both results are cached in-process for an hour.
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


def list_sources(conn) -> list[SourceInfo]:
    """Publishable sources in import order, with public statement and digitised-copy counts."""
    return _cached("sources", lambda: _list_sources(conn))


def _list_sources(conn) -> list[SourceInfo]:
    rows = conn.execute(
        "select s.code, s.name, s.kind, s.licence, s.attribution,"
        " (select max(i.finished_at)::date from import_run i"
        "   where i.source_id = s.id and i.status = 'done') last_import,"
        " count(m.id) n_statements,"
        " coalesce(sum((select count(*) from copy c where c.mention_id = m.id and c.digitised)), 0) n_digitised"
        " from source s"
        " left join source_record r on r.source_id = s.id and r.withdrawn_at is null"
        " left join mention m on m.source_record_id = r.id"
        " where s.publishable group by s.id order by s.id").fetchall()
    return [SourceInfo(code=r["code"], name=r["name"], kind=r["kind"], licence=r["licence"],
                       attribution=r["attribution"], last_import=r["last_import"],
                       n_statements=r["n_statements"], n_digitised=int(r["n_digitised"]))
            for r in rows]


def catalogue_counts(conn) -> dict[str, int]:
    """Totals over public statements: recordings with at least one, statements, copies, listenable copies."""
    return _cached("counts", lambda: _catalogue_counts(conn))


def _catalogue_counts(conn) -> dict[str, int]:
    base = ("from mention m join source_record r on r.id = m.source_record_id"
            f" join source s on s.id = r.source_id where {PUBLIC_SQL}")
    mentions = conn.execute(
        f"select count(distinct m.recording_id) recordings, count(*) statements {base}").fetchone()
    copies = conn.execute(
        "select count(*) copies, count(*) filter (where c.listen_url is not null and c.access_note is null)"
        f" listenable from copy c join mention m on m.id = c.mention_id"
        f" join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        f" where {PUBLIC_SQL}").fetchone()
    return {"recordings": mentions["recordings"], "statements": mentions["statements"],
            "copies": copies["copies"], "listenable": copies["listenable"]}

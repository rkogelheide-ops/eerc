"""Queries for the start and sources pages: per-source figures and catalogue totals.

The figures come from the snapshot the pipeline stores (catalogue.figures). Until one
exists they are computed live, which reads every mention and source record (seconds to
minutes on the full data, see docs/catalogue-frontend-perf.md). Both are cached
in-process for an hour.
"""

import time

from catalogue.figures import compute_figures, stored_figures
from catalogue.web.model import SourceInfo
from catalogue.web.timing import timed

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


def _live_figures(conn) -> dict[int | None, dict]:
    # The live computation is known to be slow; exempt it from the request time limit.
    conn.execute("set local statement_timeout = 0")
    return compute_figures(conn)


def _figures(conn) -> dict[int | None, dict]:
    """Figures by source id; key None holds the totals."""
    return _cached("figures", lambda: stored_figures(conn) or _live_figures(conn))


@timed("sources.list_sources")
def list_sources(conn) -> list[SourceInfo]:
    """Publishable sources in import order, with public statement and digitised-copy counts."""
    return _cached("sources", lambda: _list_sources(conn))


# Also timed by catalogue.db_health (the start page's own query).
SOURCES_SQL = (
    "select s.id, s.code, s.name, s.kind, s.licence, s.attribution,"
    " (select max(i.finished_at)::date from import_run i"
    "   where i.source_id = s.id and i.status = 'done') last_import"
    " from source s where s.publishable order by s.id")


def _list_sources(conn) -> list[SourceInfo]:
    figures = _figures(conn)
    rows = conn.execute(SOURCES_SQL).fetchall()
    return [SourceInfo(code=r["code"], name=r["name"], kind=r["kind"], licence=r["licence"],
                       attribution=r["attribution"], last_import=r["last_import"],
                       n_statements=figures.get(r["id"], {}).get("statements", 0),
                       n_digitised=figures.get(r["id"], {}).get("digitised", 0))
            for r in rows]


@timed("sources.catalogue_counts")
def catalogue_counts(conn) -> dict[str, int]:
    """Totals over public statements: recordings and discs with at least one, statements, copies,
    digitised and listenable copies."""
    return _cached("counts", lambda: _catalogue_counts(conn))


def _catalogue_counts(conn) -> dict[str, int]:
    total = _figures(conn)[None]
    return {"recordings": total["recordings"], "discs": total["discs"], "statements": total["statements"],
            "copies": total["copies"], "digitised": total["digitised"], "listenable": total["listenable"]}

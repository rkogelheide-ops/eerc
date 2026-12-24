"""Pre-render the heaviest person and work pages into page_cache (#111).

    python -m catalogue.jobs prerender [--limit N]

Page 1 of every person with at least MIN_CREDITS public credits and every work with at least
MIN_DISCS public discs (from the search figures, catalogue/figures.py), in every site language,
rendered through the website's own Flask app, so templates and settings are the website's. The
website serves a stored page while its render version equals its own (catalogue/web/page_cache.py).

Only pages whose data version or render version differ from the current ones are rendered, so a
repeat run without changes renders nothing. Redirects and 404s are logged and their stored
pages deleted; a page that fails to render (5xx) keeps its older stored page. A full
run deletes the pages that are no longer candidates; a --limit run (runtime estimate) keeps them.
Run it after "figures" at the end of every standard sequence (docs/pipeline.md).
"""

import logging
import time
from collections.abc import Sequence

from flask import Flask

from catalogue.progress import Progress
from catalogue.web import create_app
from catalogue.web.page_cache import current_data_version

log = logging.getLogger("catalogue.prerender")

MIN_CREDITS = 300           # persons: public credits (person_figures)
MIN_DISCS = 100             # works: public discs (work_figures)
RENDER_TIMEOUT_MS = 60000   # statement timeout while rendering; the website has 10 s (#161)
SLOW_MS = 10000             # pages slower than this are logged
BATCH = 50                  # pages per commit


def candidate_paths(conn, languages: Sequence[str], limit: int | None = None) -> list[tuple[str, str, int]]:
    """(path, kind, id) of the pages to pre-render: persons by public credits, then works by
    public discs, each descending (ties by id). limit cuts the persons and works before the
    languages are applied."""
    entities = conn.execute(
        "select kind, id from ("
        " select 'person' kind, person_id id, public_credits n, 0 part from person_figures where public_credits >= %s"
        " union all"
        " select 'work', work_id, public_discs, 1 from work_figures where public_discs >= %s) c"
        " order by part, n desc, id limit %s",
        (MIN_CREDITS, MIN_DISCS, limit)).fetchall()
    return [(f"/{lang}/{e['kind']}/{e['id']}", e["kind"], e["id"]) for e in entities for lang in languages]


def rendering_app() -> Flask:
    """The website's app with the cache read switched off, a longer statement timeout and no
    rate limit and no request records; every other setting comes from the environment, as for the website."""
    return create_app({"PAGE_CACHE_READ": False, "STATEMENT_TIMEOUT_MS": str(RENDER_TIMEOUT_MS),
                       "RATELIMIT_ENABLED": False, "REQUEST_RECORDS": False})


def prerender(conn, app: Flask, limit: int | None = None) -> dict[str, int]:
    """Render the candidates that are not up to date into page_cache; returns the counts:
    rendered, up_to_date, skipped (redirect or 404: row deleted), failed (5xx: row kept), deleted
    (rows of pages no longer candidates, full runs only)."""
    data_version = current_data_version(conn)
    render_version = app.config["RENDER_VERSION"]
    candidates = candidate_paths(conn, app.config["LANGUAGES"], limit)
    stored = {r["path"]: (r["data_version"], r["render_version"]) for r in conn.execute(
        "select path, data_version, render_version from page_cache where path = any(%s)",
        ([path for path, _kind, _id in candidates],))}
    stats = {"rendered": 0, "up_to_date": 0, "skipped": 0, "failed": 0, "deleted": 0}
    todo = [path for path, _kind, _id in candidates if stored.get(path) != (data_version, render_version)]
    stats["up_to_date"] = len(candidates) - len(todo)
    progress = Progress("prerender", len(todo))
    web = app.test_client()
    for n, path in enumerate(todo, 1):
        started = time.monotonic()
        response = web.get(path)
        ms = round((time.monotonic() - started) * 1000)
        if ms > SLOW_MS:
            log.warning("slow page %s: %d ms", path, ms)
        if response.status_code == 200:
            conn.execute(
                "insert into page_cache (path, data_version, render_version, body, render_ms)"
                " values (%s, %s, %s, %s, %s) on conflict (path) do update set data_version = excluded.data_version,"
                " render_version = excluded.render_version, body = excluded.body, rendered_at = now(),"
                " render_ms = excluded.render_ms",
                (path, data_version, render_version, response.get_data(as_text=True), ms))
            stats["rendered"] += 1
        elif response.status_code >= 500:
            # E.g. over the render timeout (#161): keep the older stored page, which the website
            # still serves; an error page would be worse.
            log.warning("failed %s: status %d after %d ms", path, response.status_code, ms)
            stats["failed"] += 1
        else:
            # Redirect (merged away) or 404: the website would not serve the stored page anyway.
            log.warning("skipped %s: status %d", path, response.status_code)
            conn.execute("delete from page_cache where path = %s", (path,))
            stats["skipped"] += 1
        if n % BATCH == 0:
            conn.commit()
        progress.advance()
    if limit is None:
        stats["deleted"] = conn.execute("delete from page_cache where not path = any(%s)",
                                        ([path for path, _kind, _id in candidates],)).rowcount
    conn.commit()
    log.info("%s", progress.line())
    return stats


def main(limit: int | None = None) -> None:
    from catalogue.db import connect, pipeline_lock

    app = rendering_app()
    with connect() as conn, pipeline_lock(conn):
        print(prerender(conn, app, limit))

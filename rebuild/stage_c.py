"""Stage C: figures, prerender and the ID carry-over measure.

Figures and prerender are today's code on the build schema. The prerender renders with the
website's app; its connections get the build schema on their search_path (the website
passes its own `options`, which would replace one given in the URL, so the prototype wraps
catalogue.db.connect while it renders).
"""

import contextlib
import statistics
import time

from catalogue import db as catalogue_db
from catalogue.figures import refresh_figures
from catalogue.prerender import candidate_paths, rendering_app
from rebuild.db import SESSION_OPTIONS
from rebuild.snapshot import ANCHOR_KINDS, Snapshot


def run_figures(conn) -> dict:
    """Today's public figures and search figures, on the build schema."""
    return refresh_figures(conn)[None] or {}


@contextlib.contextmanager
def _search_path(schema: str):
    real = catalogue_db.connect

    def connect(url=None, **kwargs):
        kwargs["options"] = f"-c search_path={schema},public {SESSION_OPTIONS} " + kwargs.get("options", "")
        return real(url, **kwargs)

    catalogue_db.connect = connect
    try:
        yield
    finally:
        catalogue_db.connect = real


def run_prerender(url: str, schema: str, limit: int | None = None) -> dict:
    """Render the pages today's prerender would pre-render; returns pages, total ms and p50/p90/max ms.

    The pages are rendered and timed, not stored: page_cache is the live website's concern."""
    with _search_path(schema):
        app = rendering_app()
        app.config["DATABASE_URL"] = url
        with catalogue_db.connect(url) as conn:
            paths = [p for p, _kind, _id in candidate_paths(conn, app.config["LANGUAGES"], limit)]
        web = app.test_client()
        times, failed = [], 0
        for path in paths:
            started = time.monotonic()
            status = web.get(path).status_code
            times.append((time.monotonic() - started) * 1000)
            failed += status != 200
    if not times:
        return {"pages": 0, "failed": 0, "total_ms": 0, "p50_ms": 0, "p90_ms": 0, "max_ms": 0}
    ordered = sorted(times)
    return {"pages": len(times), "failed": failed, "total_ms": round(sum(times)),
            "p50_ms": round(statistics.median(ordered)), "p90_ms": round(ordered[int(0.9 * (len(ordered) - 1))]),
            "max_ms": round(ordered[-1])}


def carry_over(today: Snapshot, build: Snapshot) -> dict[str, float]:
    """Per entity type, the share of today's IDs whose natural anchor the build has too."""
    out = {}
    for kind in ANCHOR_KINDS:
        today_anchors = set(today.anchors.get(kind, {}).values())
        build_anchors = set(build.anchors.get(kind, {}).values())
        out[kind] = len(today_anchors & build_anchors) / len(today_anchors) if today_anchors else 1.0
    return out

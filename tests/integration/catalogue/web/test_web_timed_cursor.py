"""Database time per request (#80): the website's connection counts its statements."""

import os

from catalogue.web import create_app, get_db, request_obs


def test_timed_cursor_counts_queries(catalogue_db):
    app = create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"]})
    with app.test_request_context("/en/"):
        conn = get_db()
        conn.execute("select 1")
        conn.execute("select pg_sleep(0.01)")
        state = request_obs()
        assert state["db_queries"] == 2
        assert state["db_ms"] >= 10
        assert state["db_connect_failed"] is False


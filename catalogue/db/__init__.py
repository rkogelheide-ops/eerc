"""Database access for the catalogue (own database, see compose.yaml)."""

import os
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

ENV_VAR = "CATALOGUE_DATABASE_URL"


def database_url(url: str | None = None) -> str:
    url = url or os.environ.get(ENV_VAR)
    if not url:
        raise RuntimeError(
            f"{ENV_VAR} is not set. Example: "
            "postgresql://eerc:dev-password@localhost:5432/catalogue"
        )
    return url


def connect(url: str | None = None, **kwargs) -> psycopg.Connection:
    """Open a connection with dict rows; url defaults to CATALOGUE_DATABASE_URL.

    kwargs go to psycopg.connect, e.g. options="-c statement_timeout=10000".
    """
    return psycopg.connect(database_url(url), row_factory=dict_row, connect_timeout=5, **kwargs)


# Key of the session-level advisory lock held by every pipeline command (import,
# re-normalisation, person lookup), so that two of them never write at the same time.
PIPELINE_LOCK = 4_242_001


@contextmanager
def pipeline_lock(conn):
    """Hold the pipeline lock for the duration; fail at once if another run holds it."""
    if not conn.execute("select pg_try_advisory_lock(%s) ok", (PIPELINE_LOCK,)).fetchone()["ok"]:
        raise RuntimeError("another pipeline run (import, persons, wikidata, person-names, renormalize,"
                           " rederive-credits, rederive-sides, backfill-discs, catalog-keys, disc-candidates, load-works, build-works) is in progress")
    conn.commit()
    try:
        yield
    finally:
        if not conn.closed:     # a lost connection has released the lock already
            conn.rollback()
            conn.execute("select pg_advisory_unlock(%s)", (PIPELINE_LOCK,))
            conn.commit()

"""The rebuild database: guard, build schemas and the swap.

A build writes into its own schema build_<n> of the rebuild database (never into the
catalogue database). Today's migrations create the schema's tables, so the website and the
gate read a build without changes. swap() makes a finished build the schema "live" and keeps
the one before as "previous" for a rollback.
"""

import os
import time
from urllib.parse import urlparse

import psycopg
from psycopg.rows import dict_row

from catalogue.db.migrate import apply_migrations, ensure_database

ENV_VAR = "REBUILD_DATABASE_URL"
DATABASE = "eerc_rebuild"
EXTENSIONS = ("pg_trgm", "unaccent")
# The database container has a 64 MB /dev/shm: parallel hash joins over large samples fail
# with "could not resize shared memory segment". work_mem: the default 4 MB sends the B steps'
# sorts and hashes over millions of credits to disk in many batches; one build session at a time.
SESSION_OPTIONS = "-c max_parallel_workers_per_gather=0 -c work_mem=256MB"


def _name(url: str) -> str:
    return urlparse(url).path.lstrip("/")


def rebuild_url(url: str | None = None) -> str:
    """The rebuild database URL (REBUILD_DATABASE_URL); refuses any database but eerc_rebuild or *_test."""
    url = url or os.environ.get(ENV_VAR)
    if not url:
        raise RuntimeError(f"{ENV_VAR} is not set, e.g. postgresql://eerc:dev-password@db:5432/{DATABASE}")
    name = _name(url)
    if name != DATABASE and not name.endswith("_test"):
        raise RuntimeError(f"refusing to build into database {name!r}: only {DATABASE!r} or a *_test database")
    return url


def connect_build(schema: str, url: str | None = None, **kwargs) -> psycopg.Connection:
    """A connection to the rebuild database whose search_path is the schema, then public."""
    return psycopg.connect(rebuild_url(url), row_factory=dict_row, connect_timeout=5,
                           options=f"-c search_path={schema},public {SESSION_OPTIONS}", **kwargs)


def _schema_exists(conn, name: str) -> bool:
    return conn.execute("select 1 from pg_namespace where nspname = %s", (name,)).fetchone() is not None


def create_schema(url: str, schema: str) -> str:
    """Create a schema with today's tables (migrations); it must not exist yet."""
    url = rebuild_url(url)
    ensure_database(url)
    with connect_build("public", url) as conn:
        if _schema_exists(conn, schema):
            raise RuntimeError(f"schema {schema} exists already")
        # The extensions stay in public, so dropping a schema never drops them.
        for ext in EXTENSIONS:
            conn.execute(f"create extension if not exists {ext} with schema public")
        conn.execute(f'create schema "{schema}"')
        conn.commit()
    with connect_build(schema, url) as conn:
        apply_migrations(conn)
    return schema


def create_build_schema(url: str, n: int) -> str:
    """Create schema build_<n> with today's tables and return its name; a number is used once."""
    try:
        return create_schema(url, f"build_{n}")
    except RuntimeError as exc:
        raise RuntimeError(f"{exc}: use a new build number") from exc


def swap(url: str, schema: str) -> float:
    """Make schema the live one in one transaction; the live one before becomes previous."""
    started = time.monotonic()
    with connect_build("public", url) as conn:
        with conn.transaction():
            if _schema_exists(conn, "previous"):
                conn.execute('drop schema "previous" cascade')
            if _schema_exists(conn, "live"):
                conn.execute('alter schema "live" rename to "previous"')
            conn.execute(f'alter schema "{schema}" rename to "live"')
    return time.monotonic() - started

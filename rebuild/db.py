"""The build schemas of the catalogue database, their guard and the swap.

A build writes into its own schema build_<n> of the catalogue database, never into the schema
"live" the website reads. Today's migrations create the schema's tables, so the website reads a
build without changes. swap() makes a finished build the schema "live" (and readable for the
website's role) and keeps the one before as "previous" for a rollback.
"""

import os
import time
from urllib.parse import urlparse

import psycopg
from psycopg.rows import dict_row

from catalogue.db.migrate import apply_migrations, ensure_database

ENV_VAR = "REBUILD_DATABASE_URL"
DATABASE = "catalogue"
EXTENSIONS = ("pg_trgm", "unaccent")
# The database container has a 64 MB /dev/shm: parallel hash joins over large samples fail
# with "could not resize shared memory segment". work_mem: the default 4 MB sends the B steps'
# sorts and hashes over millions of credits to disk in many batches; one build session at a time.
SESSION_OPTIONS = "-c max_parallel_workers_per_gather=0 -c work_mem=256MB"


def _name(url: str) -> str:
    return urlparse(url).path.lstrip("/")


def rebuild_url(url: str | None = None) -> str:
    """The URL of the database to build in: REBUILD_DATABASE_URL, else CATALOGUE_DATABASE_URL.

    Refuses any database but catalogue or a *_test one."""
    url = url or os.environ.get(ENV_VAR) or os.environ.get("CATALOGUE_DATABASE_URL")
    if not url:
        raise RuntimeError(f"neither {ENV_VAR} nor CATALOGUE_DATABASE_URL is set,"
                           f" e.g. postgresql://eerc:dev-password@db:5432/{DATABASE}")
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


def create_build_schema(url: str, n: int, scope: str = "all") -> str:
    """Create schema build_<n> with today's tables and return its name; a number is used once.

    The schema gets its marker build_info (scope, build); the scope's ID registry is seeded
    from live on its first build, and the schema's ID sequences start above it (#199)."""
    from rebuild.ids import seed_registry, start_sequences

    schema = f"build_{n}"
    try:
        create_schema(url, schema)
    except RuntimeError as exc:
        raise RuntimeError(f"{exc}: use a new build number") from exc
    with connect_build(schema, url) as conn:
        conn.execute("create table build_info (scope text not null, build int not null)")
        conn.execute("insert into build_info (scope, build) values (%s, %s)", (scope, n))
        seed_registry(conn, scope)
        start_sequences(conn, schema, scope)
        conn.commit()
    return schema


def swap(url: str, schema: str) -> float:
    """Make schema the live one in one transaction; the live one before becomes previous.

    In the same transaction the website's read-only role (if the server has it) may read the new
    live schema, and the catalogue database's search path makes "live" the default for every
    connection."""
    from psycopg import sql

    from catalogue.db.web_role import DEFAULT_ROLE

    from rebuild.ids import apply_plan, schema_build

    started = time.monotonic()
    with connect_build("public", url) as conn:
        with conn.transaction():
            marker = schema_build(conn, schema)
            if marker is not None:      # a schema from before the ID registry swaps without it
                apply_plan(conn, *marker)
            if _schema_exists(conn, "previous"):
                conn.execute('drop schema "previous" cascade')
            if _schema_exists(conn, "live"):
                conn.execute('alter schema "live" rename to "previous"')
            conn.execute(f'alter schema "{schema}" rename to "live"')
            if conn.execute("select 1 from pg_roles where rolname = %s", (DEFAULT_ROLE,)).fetchone():
                role = sql.Identifier(DEFAULT_ROLE)
                conn.execute(sql.SQL("grant usage on schema live to {}").format(role))
                conn.execute(sql.SQL("grant select on all tables in schema live to {}").format(role))
            # Not on a test database: its other tests read schema public.
            if conn.execute("select current_database() d").fetchone()["d"] == DATABASE:
                conn.execute(f"alter database {DATABASE} set search_path = live, public")
    return time.monotonic() - started

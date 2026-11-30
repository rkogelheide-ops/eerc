"""Database fixture for the shellac catalogue tests (test database only)."""

import os

import pytest

from schellack.db import connect
from schellack.db.migrate import apply_migrations, ensure_database
from tests.helpers import assert_test_database

KEEP = {"source", "schema_migrations"}


@pytest.fixture(scope="session")
def _schellack_schema():
    url = os.environ.get("SCHELLACK_DATABASE_URL")
    assert_test_database(url)
    ensure_database(url)
    with connect(url) as conn:
        conn.execute("drop schema public cascade")
        conn.execute("create schema public")
        conn.commit()
        apply_migrations(conn)
    return url


@pytest.fixture
def schellack_db(_schellack_schema):
    """An open connection to a freshly emptied catalogue test database."""
    with connect(_schellack_schema) as conn:
        tables = [r["tablename"] for r in conn.execute(
            "select tablename from pg_tables where schemaname = 'public'")
            if r["tablename"] not in KEEP]
        if tables:
            conn.execute("truncate " + ", ".join(f'"{t}"' for t in tables) + " restart identity cascade")
            conn.commit()
        yield conn

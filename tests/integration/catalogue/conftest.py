"""Database fixture for the catalogue tests (test database only)."""

import os

import pytest

from catalogue.db import connect
from catalogue.db.migrate import apply_migrations, ensure_database
from tests.helpers import assert_test_database

KEEP = {"source", "schema_migrations"}


@pytest.fixture(scope="session")
def _catalogue_schema():
    url = os.environ.get("CATALOGUE_DATABASE_URL")
    assert_test_database(url)
    ensure_database(url)
    with connect(url) as conn:
        conn.execute("drop schema public cascade")
        conn.execute("create schema public")
        conn.commit()
        apply_migrations(conn)
    return url


@pytest.fixture
def catalogue_db_url(_catalogue_schema):
    """URL of the catalogue test database (schema migrated)."""
    return _catalogue_schema


@pytest.fixture
def catalogue_db(_catalogue_schema):
    """An open connection to a freshly emptied catalogue test database."""
    with connect(_catalogue_schema) as conn:
        tables = [r["tablename"] for r in conn.execute(
            "select tablename from pg_tables where schemaname = 'public'")
            if r["tablename"] not in KEEP]
        if tables:
            conn.execute("truncate " + ", ".join(f'"{t}"' for t in tables) + " restart identity cascade")
            conn.commit()
        yield conn

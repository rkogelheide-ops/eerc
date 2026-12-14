"""Fixtures for the rebuild prototype tests (test database only)."""

import os

import pytest

from catalogue.db import connect
from tests.helpers import assert_test_database

REBUILD_SCHEMAS = ("live", "previous", "core")


def _drop_rebuild_schemas(url: str) -> None:
    with connect(url) as conn:
        names = [r["nspname"] for r in conn.execute(
            "select nspname from pg_namespace where nspname like 'build!_%%' escape '!' or nspname = any(%s)",
            (list(REBUILD_SCHEMAS),))]
        for name in names:
            conn.execute(f'drop schema "{name}" cascade')
        conn.commit()


@pytest.fixture
def rebuild_url(monkeypatch):
    """URL of the test database, with every rebuild schema dropped; also set as REBUILD_DATABASE_URL."""
    url = os.environ.get("CATALOGUE_DATABASE_URL")
    assert_test_database(url)
    monkeypatch.setenv("REBUILD_DATABASE_URL", url)
    _drop_rebuild_schemas(url)
    return url

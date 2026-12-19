"""Fixtures for the rebuild prototype tests (test database only)."""

import os

import pytest

from catalogue.db import connect
from tests.helpers import assert_test_database

REBUILD_SCHEMAS = ("live", "previous", "core")


def _drop_rebuild_schemas(url: str) -> None:
    with connect(url) as conn:
        names = [r["nspname"] for r in conn.execute(
            "select nspname from pg_namespace where (nspname like 'build!_%%' escape '!'"
            " or nspname like 'reference!_%%' escape '!' or nspname = any(%s))",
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


# --- today's pipeline on the fixtures (the reference) ---------------------------------

from pathlib import Path  # noqa: E402

from tests.rebuild_helpers import make_fixture_store  # noqa: E402
from tests.works_helpers import GND_LINES  # noqa: E402


@pytest.fixture(scope="session")
def fixture_store(tmp_path_factory) -> Path:
    return make_fixture_store(tmp_path_factory.mktemp("store"))


@pytest.fixture(scope="session")
def today_url(tmp_path_factory, fixture_store):
    """Schema `today` of the test database, filled by today's pipeline on the fixtures."""
    from tests.rebuild.today import fixture_dirs, run_today
    url = os.environ.get("CATALOGUE_DATABASE_URL")
    assert_test_database(url)
    with connect(url) as conn:
        conn.execute("drop schema if exists today cascade")
        conn.commit()
    return run_today(url, "today", fixture_dirs(), fixture_store, GND_LINES, tmp_path_factory.mktemp("today"))


@pytest.fixture(scope="session")
def today_snapshot(today_url):
    from rebuild.snapshot import snapshot
    with connect(today_url) as conn:
        return snapshot(conn)


@pytest.fixture
def today_conn(today_url):
    with connect(today_url) as conn:
        yield conn

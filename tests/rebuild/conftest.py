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

from catalogue.authorities.store import AuthorityStore  # noqa: E402
from catalogue.importers import bnf, discogs, dnb, sbn, slub  # noqa: E402
from tests.catalogue_helpers import FIXTURES  # noqa: E402
from tests.works_helpers import GND_LINES  # noqa: E402

IMPORTERS = {m.SOURCE_CODE: m for m in (slub, dnb, bnf, discogs, sbn)}


def make_fixture_store(folder: Path) -> Path:
    """An authority store for the fixtures: a GND name, a Wikidata item and its label for every GND ID
    the fixture credits carry."""
    from datetime import date
    folder.mkdir(parents=True, exist_ok=True)
    store = AuthorityStore(folder)
    for code, records in fixture_sources().items():
        for rec in records:
            for mention in IMPORTERS[code].derive(rec.payload):
                for credit in mention.persons:
                    for hint in credit.authority_hints:
                        if hint.startswith("gnd:"):
                            gnd, day = hint[4:], date(2026, 12, 14)
                            qid = f"Q{sum(map(ord, gnd))}{len(gnd)}"
                            store.put("gnd-names", gnd, f"Person {gnd}", day)
                            store.put("wikidata-by-gnd", gnd, [{"wikidata": qid, "gnd": [gnd], "birth": ["1873"]}], day)
                            store.put("wikidata-labels", qid, f"Label {gnd}", day)
    store.save()
    return folder


@pytest.fixture(scope="session")
def fixture_store(tmp_path_factory) -> Path:
    return make_fixture_store(tmp_path_factory.mktemp("store"))


def fixture_sources() -> dict:
    return {code: importer.read(FIXTURES) for code, importer in IMPORTERS.items()}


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


# --- builds of the fixtures, stage by stage ----------------------------------------------

def build_through(url: str, last: str, n: int = 1, store: Path | None = None) -> str:
    """Create build_<n>, run stage A on the fixtures and the B stages up to `last` ("a", "b1", ...)."""
    from rebuild.db import connect_build, create_build_schema
    from rebuild.stage_a import run_stage_a
    from rebuild.stage_b_recordings import run_recordings
    from rebuild.stage_b_persons import run_persons
    from rebuild.stage_b_works import run_works
    from rebuild.stage_b_merges import run_recording_merges
    from rebuild.stage_b_discs import run_discs
    import tempfile
    from tests.works_helpers import write_snapshot
    works = write_snapshot(Path(tempfile.mkdtemp()) / "works", GND_LINES)
    stages = [("b1", run_recordings), ("b2", lambda conn: run_persons(conn, store)),
              ("b3", lambda conn: run_works(conn, works)), ("b4", run_recording_merges),
              ("b5", run_discs)]
    schema = create_build_schema(url, n)
    run_stage_a(url, schema, fixture_sources(), workers=1)
    if last == "a":
        return schema
    with connect_build(schema, url) as conn:
        for name, run in stages:
            run(conn)
            conn.commit()
            if name == last:
                return schema
    raise ValueError(f"unknown stage {last!r}")

"""Fixtures for the build tests (test database only)."""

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
def rebuild_url():
    """URL of the test database, with every build schema dropped."""
    return empty_rebuild_url()


def empty_rebuild_url() -> str:
    url = os.environ.get("CATALOGUE_DATABASE_URL")
    assert_test_database(url)
    _drop_rebuild_schemas(url)
    return url


# --- today's pipeline on the fixtures, frozen (the reference) ------------------------
#
# tests/rebuild/data/today.json.gz holds what the incremental pipeline (removed with #195)
# gave on the fixtures: its snapshot, the matrix key of every mention and the number of disc
# candidates. Every rebuild stage is compared with it.
#
# #253 (sides A/B) added fixture records and split SBN/BnF entries into one mention per side, so the
# file was regenerated from the rebuild itself (the old pipeline is gone). Every member and matrix key
# of the old file kept its groups; the only changes to old members are intended: SBN DDS0554632 has its
# six credits split over two side mentions, and the two sides of BnF cb99000001q (no composer, own
# title each) no longer share a local work.
#
# #109 (Discogs credits per side) regenerated it the same way: only person credits changed. Discogs
# 1944476 loses the placeholder "Various" on its seven sides, 3042856 the release credits that repeat
# its track artists.
#
# #278 (names and titles per side) added eight fixture records and regenerated it the same way: every old
# member kept its groups, methods and matrix keys.

import gzip  # noqa: E402
import json  # noqa: E402
from pathlib import Path  # noqa: E402

from tests.rebuild_helpers import make_fixture_store  # noqa: E402

TODAY = Path(__file__).parent / "data" / "today.json.gz"


@pytest.fixture(scope="session")
def fixture_store(tmp_path_factory) -> Path:
    return make_fixture_store(tmp_path_factory.mktemp("store"))


@pytest.fixture(scope="session")
def today_reference() -> dict:
    with gzip.open(TODAY, "rt", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="session")
def today_snapshot(today_reference):
    from rebuild.snapshot import Snapshot
    return Snapshot(
        groups={k: {m: frozenset(g) for m, g in v.items()} for k, v in today_reference["groups"].items()},
        methods={k: {m: frozenset(g) for m, g in v.items()} for k, v in today_reference["methods"].items()},
        anchors={k: {int(i): a for i, a in v.items()} for k, v in today_reference["anchors"].items()})

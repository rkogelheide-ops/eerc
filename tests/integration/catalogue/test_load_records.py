# The test loader: source records through stage A and the B stages into the test schema (#234).

import pytest

from catalogue.importers import dnb, slub
from tests.catalogue_helpers import FIXTURES
from tests.catalogue_web_data import add_statement
from tests.rebuild_helpers import load_records


def test_load_records_writes_and_links_the_fixtures(catalogue_db):
    load_records(catalogue_db, {"slub": slub.read(FIXTURES), "dnb": dnb.read(FIXTURES)})
    assert catalogue_db.execute("select count(*) n from mention where link_status is not null").fetchone()["n"] > 0


def test_load_records_twice_adds_the_records(catalogue_db):
    load_records(catalogue_db, {"slub": slub.read(FIXTURES)})
    load_records(catalogue_db, {"dnb": dnb.read(FIXTURES)})
    n = catalogue_db.execute("select count(distinct source_id) n from source_record").fetchone()["n"]
    assert n == 2


def test_load_records_after_hand_made_rows_keeps_both(catalogue_db):
    add_statement(catalogue_db, external_id="hand-1")
    load_records(catalogue_db, {"dnb": dnb.read(FIXTURES)})
    assert catalogue_db.execute(
        "select count(*) n from source_record where external_id = 'hand-1'").fetchone()["n"] == 1
    assert catalogue_db.execute("select count(*) n from source_record").fetchone()["n"] > 1


def test_load_records_restores_the_search_indexes(catalogue_db):
    gin = "select count(*) n from pg_indexes where schemaname = 'public' and indexdef like '%USING gin%'"
    before = catalogue_db.execute(gin).fetchone()["n"]
    load_records(catalogue_db, {"dnb": dnb.read(FIXTURES)})
    assert catalogue_db.execute(gin).fetchone()["n"] == before > 0


def test_a_failed_stage_still_restores_the_search_indexes(catalogue_db, monkeypatch):
    from rebuild import stage_b_recordings

    def fail(conn):
        raise RuntimeError("B1 failed")

    gin = "select count(*) n from pg_indexes where schemaname = 'public' and indexdef like '%USING gin%'"
    before = catalogue_db.execute(gin).fetchone()["n"]
    monkeypatch.setattr(stage_b_recordings, "run_recordings", fail)
    with pytest.raises(RuntimeError):
        load_records(catalogue_db, {"dnb": dnb.read(FIXTURES)})
    assert catalogue_db.execute(gin).fetchone()["n"] == before > 0
    assert catalogue_db.execute("select to_regclass('_deferred_index') t").fetchone()["t"] is None


def test_load_records_with_b2_creates_persons(catalogue_db):
    load_records(catalogue_db, {"slub": slub.read(FIXTURES)}, stages=("b1", "b2"))
    assert catalogue_db.execute("select count(*) n from person").fetchone()["n"] > 0


def test_load_records_rejects_an_unknown_source(catalogue_db):
    with pytest.raises(ValueError):
        load_records(catalogue_db, {"closed": []})


def test_load_records_rejects_an_unknown_stage(catalogue_db):
    with pytest.raises(ValueError):
        load_records(catalogue_db, {}, stages=("b9",))

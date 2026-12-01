# Schema and migration runner of the catalogue database.

import pytest

from catalogue.db import connect
from catalogue.db.migrate import apply_migrations


def test_all_tables_exist(catalogue_db):
    names = {r["tablename"] for r in catalogue_db.execute(
        "select tablename from pg_tables where schemaname = 'public'")}
    assert {"source", "import_run", "source_record", "recording", "recording_redirect",
            "recording_split", "mention", "link_decision", "copy", "person",
            "person_redirect", "mention_person", "person_conflict",
            "schema_migrations"} <= names


def test_second_apply_does_nothing(catalogue_db):
    assert apply_migrations(catalogue_db) == []


def test_sources_seeded(catalogue_db):
    rows = {r["code"]: r for r in catalogue_db.execute("select * from source")}
    assert set(rows) == {"slub", "dnb", "bnf", "discogs"}
    assert rows["discogs"]["kind"] == "discography"
    assert all(r["publishable"] for r in rows.values())
    assert rows["bnf"]["licence"] == "Licence Ouverte 2.0"


def test_unaccent_wrapper_is_usable_in_index(catalogue_db):
    assert catalogue_db.execute("select catalogue_unaccent('Pathé Frères') as v").fetchone()["v"] == "Pathe Freres"


def test_connect_without_url_fails_clearly(monkeypatch):
    monkeypatch.delenv("CATALOGUE_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="CATALOGUE_DATABASE_URL"):
        connect()


def test_person_ids_are_indexed(catalogue_db):
    # The Wikidata rows match persons by any of these IDs; without indexes each
    # row scanned all persons (180,000 on full data).
    rows = catalogue_db.execute("select indexdef from pg_indexes where tablename = 'person'").fetchall()
    defs = " ".join(r["indexdef"] for r in rows)
    for column in ("bnf", "discogs", "viaf", "musicbrainz"):
        assert f"({column})" in defs, column
    assert "gin (isni)" in defs


def test_public_lookups_are_covered_by_indexes(catalogue_db):
    # Counting a person's public credits looks up mention and source_record once per
    # credit (~4,000 for Caruso); covering indexes answer them without the wide heaps.
    rows = catalogue_db.execute(
        "select indexname, indexdef from pg_indexes where tablename in ('mention', 'source_record')").fetchall()
    defs = {r["indexname"]: r["indexdef"] for r in rows}
    assert "(id) INCLUDE (source_record_id, recording_id)" in defs["mention_id_cover"]
    assert "(id) INCLUDE (source_id) WHERE (withdrawn_at IS NULL)" in defs["source_record_public"]

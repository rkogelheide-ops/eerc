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

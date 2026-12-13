# Job catalog-keys: write the issue rows of records that have none or an old version.

from catalogue import catalog_keys
from catalogue.importers import bnf, discogs, dnb, sbn, slub
from catalogue.importers.flow import run_import
from catalogue.labels import parse_registry
from tests.catalogue_helpers import FIXTURES

HEADER = b"id,name,family,parent_id,dnb_label_code,discogs_ids,wikidata,aliases\n"


def _import(conn):
    for importer in (discogs, dnb, bnf, slub, sbn):
        run_import(conn, importer, importer.read(FIXTURES), complete=True)


def _state(conn):
    rows = conn.execute(
        "select r.external_id, i.position, i.label_raw, i.catalog_raw, i.label_id, i.parent_label_id, i.family,"
        " i.catalog_key, i.catalog_body, i.kind, i.qualifier, i.uncertain, i.normalizer_version"
        " from record_issue i join source_record r on r.id = i.source_record_id"
        " order by r.external_id, i.position").fetchall()
    versions = conn.execute("select external_id, issues_version from source_record order by external_id").fetchall()
    return [dict(r) for r in rows], [dict(v) for v in versions]


def _clear(conn):
    conn.execute("delete from record_issue")
    conn.execute("update source_record set issues_version = null")
    conn.commit()


def test_refresh_restores_what_the_import_wrote(catalogue_db):
    _import(catalogue_db)
    before = _state(catalogue_db)
    _clear(catalogue_db)
    n = catalog_keys.refresh(catalogue_db, batch_size=3)
    assert n == len(before[1])
    assert _state(catalogue_db) == before


def test_second_run_writes_nothing(catalogue_db):
    _import(catalogue_db)
    assert catalog_keys.refresh(catalogue_db) == 0


def test_changed_registry_makes_every_record_stale(catalogue_db):
    _import(catalogue_db)
    total = catalogue_db.execute("select count(*) n from source_record").fetchone()["n"]
    other = parse_registry(HEADER + b"1,Odeon,lindstrom,,LC 0015,,,\n")
    assert catalog_keys.refresh(catalogue_db, registry=other) == total
    keys = {r["catalog_key"] for r in catalogue_db.execute(
        "select catalog_key from record_issue where label_raw = 'Odeon (LC 0015)'")}
    assert keys == {"label:1|O|11756|", "label:1|RXX|80789|", "label:1|RXX|80788|", "label:1||311637|"}


def test_limit_stops_early(catalogue_db):
    _import(catalogue_db)
    _clear(catalogue_db)
    assert catalog_keys.refresh(catalogue_db, batch_size=2, limit=3) == 3
    left = catalogue_db.execute("select count(*) n from source_record where issues_version is null").fetchone()["n"]
    assert left > 0
    assert catalog_keys.refresh(catalogue_db) == left


def test_refresh_covers_every_importer():
    # A source the import knows but catalog-keys does not would raise KeyError on its first stale record.
    from catalogue.importers.__main__ import IMPORTERS
    assert set(catalog_keys.IMPORTERS) == set(IMPORTERS)

# Backfill job for discs: existing records (imported before migration 009) get a disc and a title.

from catalogue import discs
from catalogue.importers import discogs, dnb
from catalogue.importers.flow import run_import
from tests.catalogue_helpers import FIXTURES


def _imported_without_discs(conn):
    """Fixture records as they look right after migration 009 on old data."""
    run_import(conn, discogs, discogs.read(FIXTURES), complete=True)
    run_import(conn, dnb, dnb.read(FIXTURES), complete=True)
    conn.execute("update source_record set disc_id = null, title = null")
    conn.commit()


def _rows(conn):
    return conn.execute(
        "select r.id, r.disc_id, r.title, r.payload->>'title' release_title, s.code,"
        " (select m.title from mention m where m.source_record_id = r.id order by m.id limit 1) first_title"
        " from source_record r join source s on s.id = r.source_id order by r.id").fetchall()


def test_backfill_gives_each_record_its_own_disc(catalogue_db):
    _imported_without_discs(catalogue_db)
    rows = _rows(catalogue_db)
    assert discs.backfill(catalogue_db) == len(rows)
    rows = _rows(catalogue_db)
    disc_ids = [r["disc_id"] for r in rows]
    assert None not in disc_ids and len(set(disc_ids)) == len(rows)
    known = {r["id"] for r in catalogue_db.execute("select id from disc")}
    assert set(disc_ids) <= known


def test_backfill_titles(catalogue_db):
    _imported_without_discs(catalogue_db)
    discs.backfill(catalogue_db)
    rows = _rows(catalogue_db)
    assert {r["code"] for r in rows} == {"discogs", "dnb"}
    for r in rows:
        expected = r["release_title"] if r["code"] == "discogs" else r["first_title"]
        assert r["title"] == expected, r


def test_backfill_twice_changes_nothing(catalogue_db):
    _imported_without_discs(catalogue_db)
    discs.backfill(catalogue_db)
    before = _rows(catalogue_db)
    assert discs.backfill(catalogue_db) == 0
    assert _rows(catalogue_db) == before


def test_small_batches_and_limit(catalogue_db):
    _imported_without_discs(catalogue_db)
    total = len(_rows(catalogue_db))
    assert discs.backfill(catalogue_db, batch_size=1, limit=2) == 2
    assert sum(r["disc_id"] is None for r in _rows(catalogue_db)) == total - 2
    assert discs.backfill(catalogue_db, batch_size=1) == total - 2
    assert all(r["disc_id"] is not None for r in _rows(catalogue_db))


def test_existing_title_is_kept(catalogue_db):
    _imported_without_discs(catalogue_db)
    rid = _rows(catalogue_db)[0]["id"]
    catalogue_db.execute("update source_record set title = 'Kept' where id = %s", (rid,))
    catalogue_db.commit()
    discs.backfill(catalogue_db)
    assert next(r for r in _rows(catalogue_db) if r["id"] == rid)["title"] == "Kept"

# Old source entry URLs answer 301 to the disc of their record.

from tests.catalogue_web_data import add_statement, closed_source, disc_of, load_fixtures


def test_entry_redirects_to_disc(web, catalogue_db):
    add_statement(catalogue_db, external_id="e1", recording_key=None)
    disc = disc_of(catalogue_db, "dnb", "e1")
    r = web.get("/en/entry/dnb/e1")
    assert r.status_code == 301 and r.headers["Location"].endswith(f"/en/disc/{disc}")
    r = web.get("/entry/dnb/e1", headers={"Accept-Language": "de"}, follow_redirects=True)
    assert r.status_code == 200 and r.request.path == f"/de/disc/{disc}"


def test_entry_with_slash_in_id(web, catalogue_db):
    load_fixtures(catalogue_db)
    ext = catalogue_db.execute(
        "select r.external_id from source_record r join source s on s.id = r.source_id"
        " where s.code = 'bnf' and r.external_id like '%%/%%' limit 1").fetchone()["external_id"]
    r = web.get(f"/en/entry/bnf/{ext}")
    assert r.status_code == 301 and r.headers["Location"].endswith(f"/en/disc/{disc_of(catalogue_db, 'bnf', ext)}")


def test_entry_of_withdrawn_record_redirects(web, catalogue_db):
    add_statement(catalogue_db, external_id="gone", withdrawn=True)
    r = web.get("/en/entry/dnb/gone")
    assert r.status_code == 301
    assert web.get(r.headers["Location"]).status_code == 410


def test_entry_unknown_or_closed_is_404(web, catalogue_db):
    code = closed_source(catalogue_db)
    add_statement(catalogue_db, source=code, external_id="x1")
    assert web.get(f"/en/entry/{code}/x1").status_code == 404
    assert web.get("/en/entry/nosuch/x1").status_code == 404
    assert web.get("/en/entry/dnb/missing").status_code == 404


def test_entry_of_record_without_disc_is_404(web, catalogue_db):
    add_statement(catalogue_db, external_id="old")
    catalogue_db.execute("update source_record set disc_id = null")
    catalogue_db.commit()
    assert web.get("/en/entry/dnb/old").status_code == 404

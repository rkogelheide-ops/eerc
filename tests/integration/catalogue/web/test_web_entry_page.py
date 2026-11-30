# Source entry page: statements with and without a recording, withdrawn, closed, slashes in IDs.

from tests.catalogue_web_data import add_statement, closed_source, load_fixtures, recording_of_dnb


def test_entry_links_to_recording(web, catalogue_db):
    load_fixtures(catalogue_db)
    rid = recording_of_dnb(catalogue_db, "380749696")
    r = web.get("/en/entry/dnb/380749696")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert f'href="/en/recording/{rid}"' in html and "Recording page" in html
    assert "Tauber" in html


def test_unlinked_statement_is_shown(web, catalogue_db):
    add_statement(catalogue_db, external_id="u1", recording_key=None, title="Lonely Title")
    r = web.get("/en/entry/dnb/u1")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "Lonely Title" in html
    assert "not linked to a recording" in html and "Recording page" not in html
    assert "keiner Aufnahme zugeordnet" in web.get("/de/entry/dnb/u1").get_data(as_text=True)


def test_withdrawn_is_410_without_data(web, catalogue_db):
    add_statement(catalogue_db, external_id="gone1", title="Secret Title", withdrawn=True)
    r = web.get("/en/entry/dnb/gone1")
    html = r.get_data(as_text=True)
    assert r.status_code == 410
    assert "The source no longer provides this record." in html and "Secret Title" not in html
    assert "Die Quelle stellt diesen Eintrag nicht mehr bereit." in web.get("/de/entry/dnb/gone1").get_data(as_text=True)


def test_closed_source_and_unknown_are_404(web, catalogue_db):
    code = closed_source(catalogue_db)
    add_statement(catalogue_db, source=code, external_id="x1", title="Hidden")
    assert web.get(f"/en/entry/{code}/x1").status_code == 404
    assert web.get("/en/entry/nosuch/x1").status_code == 404
    assert web.get("/en/entry/dnb/missing").status_code == 404


def test_external_id_with_slash(web, catalogue_db):
    load_fixtures(catalogue_db)
    ext = catalogue_db.execute(
        "select r.external_id from source_record r join source s on s.id = r.source_id"
        " where s.code = 'bnf' and r.external_id like '%%/%%' limit 1").fetchone()["external_id"]
    r = web.get(f"/en/entry/bnf/{ext}")
    assert r.status_code == 200
    assert web.get(f"/entry/bnf/{ext}", headers={"Accept-Language": "de"}).headers["Location"].endswith(
        f"/de/entry/bnf/{ext}")

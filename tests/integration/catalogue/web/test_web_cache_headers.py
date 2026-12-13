# Cache headers of the catalogue website (#111): Cache-Control, ETag and 304.

import os

import pytest

from catalogue.web import create_app
from tests.catalogue_web_data import add_person, add_statement, disc_of

MAX_AGE = "public, max-age=600"


@pytest.fixture
def app(catalogue_db):
    return create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"]})


def _person(conn) -> int:
    pid = add_person(conn, "Test, Person")
    add_statement(conn, external_id="s1", credits=(("Test", "Tenor", pid),))
    return pid


def _figures(conn, computed_at: str) -> None:
    conn.execute("delete from public_figures")
    conn.execute("insert into public_figures (source_id, statements, recordings, copies, digitised, listenable,"
                 " computed_at) values (null, 0, 0, 0, 0, 0, %s)", (computed_at,))
    conn.commit()


def test_person_page_has_etag_and_max_age(app, catalogue_db):
    pid = _person(catalogue_db)
    response = app.test_client().get(f"/en/person/{pid}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == MAX_AGE
    assert response.headers["ETag"].startswith('W/"')


def test_matching_if_none_match_gives_304(app, catalogue_db):
    pid = _person(catalogue_db)
    web = app.test_client()
    etag = web.get(f"/en/person/{pid}").headers["ETag"]
    response = web.get(f"/en/person/{pid}", headers={"If-None-Match": etag})
    assert response.status_code == 304 and response.data == b""
    assert response.headers["Cache-Control"] == MAX_AGE


def test_cached_page_304_without_rendering(app, catalogue_db):
    pid = _person(catalogue_db)
    web = app.test_client()
    catalogue_db.execute("insert into page_cache (path, data_version, render_version, body, render_ms)"
                         " values (%s, null, %s, '<p>cached</p>', 1)",
                         (f"/en/person/{pid}", app.config["RENDER_VERSION"]))
    catalogue_db.commit()
    etag = web.get(f"/en/person/{pid}").headers["ETag"]
    response = web.get(f"/en/person/{pid}", headers={"If-None-Match": etag})
    assert response.status_code == 304


def test_cached_and_live_etag_differ_by_data_version(app, catalogue_db):
    pid = _person(catalogue_db)
    _figures(catalogue_db, "2026-12-13T00:00:00+00:00")
    catalogue_db.execute("insert into page_cache (path, data_version, render_version, body, render_ms)"
                         " values (%s, '2026-12-01T00:00:00+00:00', %s, '<p>cached</p>', 1)",
                         (f"/en/person/{pid}", app.config["RENDER_VERSION"]))
    catalogue_db.commit()
    web = app.test_client()
    cached = web.get(f"/en/person/{pid}")
    assert cached.get_data(as_text=True) == "<p>cached</p>"
    catalogue_db.execute("delete from page_cache")
    catalogue_db.commit()
    live = web.get(f"/en/person/{pid}")
    assert "cached" not in live.get_data(as_text=True)
    assert cached.headers["ETag"] != live.headers["ETag"]


def test_etag_changes_with_data_version(app, catalogue_db):
    pid = _person(catalogue_db)
    web = app.test_client()
    _figures(catalogue_db, "2026-12-01T00:00:00+00:00")
    first = web.get(f"/en/person/{pid}").headers["ETag"]
    _figures(catalogue_db, "2026-12-13T00:00:00+00:00")
    response = web.get(f"/en/person/{pid}", headers={"If-None-Match": first})
    assert response.status_code == 200 and response.headers["ETag"] != first


def test_work_page_has_etag(app, catalogue_db):
    from tests.catalogue_web_data import add_work

    w = add_work(catalogue_db, "Habanera")
    response = app.test_client().get(f"/en/work/{w}")
    assert response.status_code == 200 and response.headers["ETag"].startswith('W/"')


def test_disc_page_has_max_age_but_no_etag(app, catalogue_db):
    add_statement(catalogue_db, external_id="d1")
    response = app.test_client().get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'd1')}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == MAX_AGE and "ETag" not in response.headers


def test_search_is_no_store(app, catalogue_db):
    response = app.test_client().get("/en/search?q=Tauber")
    assert response.headers["Cache-Control"] == "no-store"


def test_redirect_and_404_have_no_cache_control(app, catalogue_db):
    pid = _person(catalogue_db)
    web = app.test_client()
    redirect = web.get(f"/person/{pid}")
    missing = web.get(f"/en/person/{pid + 1000}")
    assert redirect.status_code == 302 and "Cache-Control" not in redirect.headers
    assert missing.status_code == 404 and "Cache-Control" not in missing.headers


def test_health_and_robots_have_no_cache_control(app, catalogue_db):
    web = app.test_client()
    assert "Cache-Control" not in web.get("/health").headers
    assert "Cache-Control" not in web.get("/robots.txt").headers

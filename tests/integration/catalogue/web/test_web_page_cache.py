# The website serves pre-rendered person and work pages from page_cache (#111).

import os

import psycopg
import pytest

from catalogue.persons import merge_persons
from catalogue.web import create_app
from catalogue.web import page_cache
from tests.catalogue_web_data import add_person, add_statement, add_work

MARKER = "<p>cached-marker</p>"


@pytest.fixture
def app(catalogue_db):
    return create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"]})


def _person(conn, name="Test, Person") -> int:
    """A person with one public credit (a person without credits is a 404)."""
    pid = add_person(conn, name)
    add_statement(conn, external_id=f"s-{pid}", credits=((name, "Tenor", pid),))
    return pid


def _cache(conn, path, render_version, data_version=None, body=MARKER):
    conn.execute("insert into page_cache (path, data_version, render_version, body, render_ms)"
                 " values (%s, %s, %s, %s, 1)", (path, data_version, render_version, body))
    conn.commit()


def _html(app, url):
    response = app.test_client().get(url)
    return response.status_code, response.get_data(as_text=True)


def test_cached_person_page_is_served(app, catalogue_db):
    pid = _person(catalogue_db)
    _cache(catalogue_db, f"/en/person/{pid}", app.config["RENDER_VERSION"])
    assert _html(app, f"/en/person/{pid}") == (200, MARKER)


def test_other_render_version_renders_live(app, catalogue_db):
    pid = _person(catalogue_db)
    _cache(catalogue_db, f"/en/person/{pid}", "0000000000000000")
    status, html = _html(app, f"/en/person/{pid}")
    assert status == 200 and "cached-marker" not in html and "Test" in html


def test_older_data_version_is_still_served(app, catalogue_db):
    pid = _person(catalogue_db)
    catalogue_db.execute("insert into public_figures (source_id, statements, recordings, copies, digitised,"
                         " listenable, computed_at) values (null, 0, 0, 0, 0, 0, now())")
    _cache(catalogue_db, f"/en/person/{pid}", app.config["RENDER_VERSION"],
           data_version="2020-01-01T00:00:00+00:00")
    assert _html(app, f"/en/person/{pid}") == (200, MARKER)


def test_merged_person_redirects_not_cached(app, catalogue_db):
    a = _person(catalogue_db, "Test, A")
    b = _person(catalogue_db, "Test, B")
    _cache(catalogue_db, f"/en/person/{a}", app.config["RENDER_VERSION"])
    merge_persons(catalogue_db, b, a)
    catalogue_db.commit()
    response = app.test_client().get(f"/en/person/{a}")
    assert response.status_code == 301 and response.headers["Location"].endswith(f"/en/person/{b}")


def test_deleted_person_not_cached(app, catalogue_db):
    pid = _person(catalogue_db)
    _cache(catalogue_db, f"/en/person/{pid}", app.config["RENDER_VERSION"])
    catalogue_db.execute("delete from mention_person where person_id = %s", (pid,))
    catalogue_db.execute("delete from person where id = %s", (pid,))
    catalogue_db.commit()
    assert _html(app, f"/en/person/{pid}")[0] == 404


def test_query_string_renders_live(app, catalogue_db):
    pid = _person(catalogue_db)
    _cache(catalogue_db, f"/en/person/{pid}", app.config["RENDER_VERSION"])
    status, html = _html(app, f"/en/person/{pid}?page=1")
    assert status == 200 and "cached-marker" not in html


def test_cached_work_page_is_served(app, catalogue_db):
    w = add_work(catalogue_db, "Habanera")
    _cache(catalogue_db, f"/en/work/{w}", app.config["RENDER_VERSION"])
    assert _html(app, f"/en/work/{w}") == (200, MARKER)


def test_redirected_work_not_cached(app, catalogue_db):
    a, b = add_work(catalogue_db, "A"), add_work(catalogue_db, "B")
    _cache(catalogue_db, f"/en/work/{a}", app.config["RENDER_VERSION"])
    catalogue_db.execute("insert into work_redirect (old_id, new_id) values (%s, %s)", (a, b))
    catalogue_db.commit()
    response = app.test_client().get(f"/en/work/{a}")
    assert response.status_code == 301 and response.headers["Location"].endswith(f"/en/work/{b}")


def test_cache_of_other_language_not_used(app, catalogue_db):
    pid = _person(catalogue_db)
    _cache(catalogue_db, f"/de/person/{pid}", app.config["RENDER_VERSION"])
    assert "cached-marker" not in _html(app, f"/en/person/{pid}")[1]


def test_missing_table_falls_back_to_live(app, catalogue_db, monkeypatch):
    pid = _person(catalogue_db)

    def missing(*_args):
        raise psycopg.errors.UndefinedTable("relation \"page_cache\" does not exist")

    monkeypatch.setattr(page_cache, "_lookup", missing)
    status, html = _html(app, f"/en/person/{pid}")
    assert status == 200 and "Test" in html


def test_cache_read_off_renders_live(catalogue_db):
    app = create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"], "PAGE_CACHE_READ": False})
    pid = _person(catalogue_db)
    _cache(catalogue_db, f"/en/person/{pid}", app.config["RENDER_VERSION"])
    assert "cached-marker" not in _html(app, f"/en/person/{pid}")[1]


def test_cache_lookup_runs_on_the_read_only_connection(app, catalogue_db):
    pid = _person(catalogue_db)
    _cache(catalogue_db, f"/en/person/{pid}", app.config["RENDER_VERSION"])
    seen = []
    real = page_cache._lookup

    def spy(conn, *args):
        seen.append(conn.read_only)
        return real(conn, *args)

    page_cache._lookup = spy
    try:
        assert _html(app, f"/en/person/{pid}") == (200, MARKER)
    finally:
        page_cache._lookup = real
    assert seen == [True]

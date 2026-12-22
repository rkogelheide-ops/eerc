# The prerender job (#111): heavy person and work pages rendered into page_cache.

import os

import pytest

from catalogue import prerender
from catalogue.figures import refresh_figures
from catalogue.web import create_app
from tests.catalogue_web_data import add_person, add_statement, add_work, link_work


@pytest.fixture(autouse=True)
def _low_thresholds(monkeypatch):
    monkeypatch.setattr(prerender, "MIN_CREDITS", 1)
    monkeypatch.setattr(prerender, "MIN_DISCS", 1)
    monkeypatch.setenv("CATALOGUE_LANGUAGES", "en")


@pytest.fixture
def data(catalogue_db):
    """One person with a credit and one work with a linked disc; figures stored."""
    pid = add_person(catalogue_db, "Test, Person")
    _rec, mention = add_statement(catalogue_db, external_id="s1", credits=(("Test", "Tenor", pid),))
    w = add_work(catalogue_db, "Habanera")
    link_work(catalogue_db, mention, w)
    refresh_figures(catalogue_db)
    return {"person": pid, "work": w}


def _rows(conn) -> dict[str, dict]:
    conn.rollback()
    return {r["path"]: r for r in conn.execute("select * from page_cache")}


def test_candidates_persons_then_works_by_count(catalogue_db, data):
    other = add_person(catalogue_db, "Other, Person")
    for i in range(2):
        add_statement(catalogue_db, external_id=f"o{i}", matrix_raw=f"Be {i + 1}",
                      recording_key=f"lindstrom|BE|{i + 1}|", credits=(("Other", "Tenor", other),))
    refresh_figures(catalogue_db)
    assert prerender.candidate_paths(catalogue_db, ("en", "de")) == [
        (f"/en/person/{other}", "person", other), (f"/de/person/{other}", "person", other),
        (f"/en/person/{data['person']}", "person", data["person"]),
        (f"/de/person/{data['person']}", "person", data["person"]),
        (f"/en/work/{data['work']}", "work", data["work"]), (f"/de/work/{data['work']}", "work", data["work"])]
    assert [p for p, _k, _i in prerender.candidate_paths(catalogue_db, ("en",), limit=1)] == [f"/en/person/{other}"]


def test_prerender_stores_candidates(catalogue_db, data):
    app = prerender.rendering_app()
    stats = prerender.prerender(catalogue_db, app)
    rows = _rows(catalogue_db)
    assert set(rows) == {f"/en/person/{data['person']}", f"/en/work/{data['work']}"}
    assert {r["render_version"] for r in rows.values()} == {app.config["RENDER_VERSION"]}
    assert stats == {"rendered": 2, "up_to_date": 0, "skipped": 0, "failed": 0, "deleted": 0}


def test_cached_page_equals_live_render(catalogue_db, data):
    prerender.prerender(catalogue_db, prerender.rendering_app())
    live = create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"], "PAGE_CACHE_READ": False})
    for path, row in _rows(catalogue_db).items():
        assert row["body"] == live.test_client().get(path).get_data(as_text=True)


def test_rendering_app_matches_the_website_version(catalogue_db, data):
    website = create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"]})
    assert prerender.rendering_app().config["RENDER_VERSION"] == website.config["RENDER_VERSION"]


def test_repeat_run_renders_nothing(catalogue_db, data):
    app = prerender.rendering_app()
    prerender.prerender(catalogue_db, app)
    assert prerender.prerender(catalogue_db, app) == {"rendered": 0, "up_to_date": 2, "skipped": 0, "failed": 0, "deleted": 0}


def test_new_data_version_rerenders(catalogue_db, data):
    app = prerender.rendering_app()
    prerender.prerender(catalogue_db, app)
    add_statement(catalogue_db, external_id="s2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  credits=(("Test", "Tenor", data["person"]),))
    refresh_figures(catalogue_db)
    assert prerender.prerender(catalogue_db, app)["rendered"] == 2


def test_non_candidate_rows_deleted_on_full_run_only(catalogue_db, data):
    app = prerender.rendering_app()
    catalogue_db.execute("insert into page_cache (path, render_version, body, render_ms)"
                         " values ('/en/person/999999', 'x', 'old', 1)")
    catalogue_db.commit()
    prerender.prerender(catalogue_db, app, limit=1)
    assert "/en/person/999999" in _rows(catalogue_db)
    assert prerender.prerender(catalogue_db, app)["deleted"] == 1
    assert "/en/person/999999" not in _rows(catalogue_db)


def test_redirected_person_skipped(catalogue_db, data):
    other = add_person(catalogue_db, "Other, Person")
    catalogue_db.execute("insert into page_cache (path, render_version, body, render_ms) values (%s, 'x', 'old', 1)",
                         (f"/en/person/{data['person']}",))
    catalogue_db.execute("insert into person_redirect (old_id, new_id) values (%s, %s)", (data["person"], other))
    catalogue_db.commit()
    stats = prerender.prerender(catalogue_db, prerender.rendering_app())
    assert stats["skipped"] == 1 and stats["rendered"] == 1
    assert f"/en/person/{data['person']}" not in _rows(catalogue_db)


def test_prerendered_page_has_no_localhost_link(catalogue_db, data):
    prerender.prerender(catalogue_db, prerender.rendering_app())
    for row in _rows(catalogue_db).values():
        assert "http://localhost" not in row["body"]


def test_render_error_keeps_the_stored_page(catalogue_db, data, monkeypatch):
    """A page that fails to render (e.g. over the 60 s timeout) keeps its older stored page:
    the website still serves it, which beats an error page (owner decision on staleness)."""
    path = f"/en/person/{data['person']}"
    app = prerender.rendering_app()
    catalogue_db.execute("insert into page_cache (path, data_version, render_version, body, render_ms)"
                         " values (%s, '2020-01-01T00:00:00+00:00', %s, 'older', 1)", (path, app.config["RENDER_VERSION"]))
    catalogue_db.commit()

    def fail(*_args, **_kwargs):
        raise RuntimeError("canceling statement due to statement timeout")

    monkeypatch.setattr("catalogue.web.views.get_person", fail)
    stats = prerender.prerender(catalogue_db, app)
    assert stats["failed"] == 1 and stats["skipped"] == 0
    assert _rows(catalogue_db)[path]["body"] == "older"


def test_cache_ignores_placeholder_pages(catalogue_db, data):
    """#162: a stored page of a person that is now a placeholder is not served."""
    from catalogue.web.page_cache import cached_page
    path = f"/en/person/{data['person']}"
    catalogue_db.execute("insert into page_cache (path, render_version, body, render_ms) values (%s, 'v', 'old', 1)",
                         (path,))
    catalogue_db.commit()
    assert cached_page(catalogue_db, "person", data["person"], path, "v") is not None
    catalogue_db.execute("update person set kind = 'placeholder' where id = %s", (data["person"],))
    catalogue_db.commit()
    assert cached_page(catalogue_db, "person", data["person"], path, "v") is None

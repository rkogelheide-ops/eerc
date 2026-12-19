# Smoke checks at /health/smoke: what a deploy proves against the real database (#112).

import os

from catalogue.web import create_app
from catalogue.web.smoke import run_checks
from tests.catalogue_web_data import add_person, add_statement

WORDS = {"ok", "fail", "empty", "skipped"}


def _sembach(conn) -> int:
    pid = add_person(conn, "Sembach, Johannes")
    add_statement(conn, external_id="c1", title="Sembach sings", credits=(("Johannes Sembach", "Tenor", pid),))
    return pid


def test_smoke_ok_with_data(web, catalogue_db):
    _sembach(catalogue_db)
    response = web.get("/health/smoke")
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["status"] == "ok"
    assert body["checks"]["search"] == "ok" and body["checks"]["person_page"] == "ok"
    assert body["checks"]["settings"] == "skipped"     # not deployed: APP_ENV is test


def test_smoke_empty_catalogue(web, catalogue_db):
    response = web.get("/health/smoke")
    body = response.get_json()
    assert response.status_code == 200
    assert body["status"] == "empty"
    assert body["checks"]["search"] == body["checks"]["person_page"] == "empty"


def test_smoke_fails_without_person_hit(web, catalogue_db):
    add_statement(catalogue_db, external_id="c1", title="Sembach")
    response = web.get("/health/smoke")
    assert response.status_code == 503
    assert response.get_json()["checks"]["person_page"] == "fail"


def test_smoke_response_contains_no_data(web, catalogue_db):
    pid = _sembach(catalogue_db)
    response = web.get("/health/smoke")
    body = response.get_json()
    assert set(body) == {"status", "checks"}
    assert set(body["checks"].values()) <= WORDS
    text = response.get_data(as_text=True)
    assert "Sembach" not in text and str(pid) not in text.replace('"', " ").split()


def test_read_only_role_fails_for_writer(catalogue_db):
    app = create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"], "APP_ENV": "staging"})
    with app.test_request_context():
        report = run_checks(catalogue_db, app, {})
    assert report["checks"]["read_only_role"] == "fail"

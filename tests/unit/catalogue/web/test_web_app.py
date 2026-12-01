import pytest
from flask import url_for

from catalogue.web import create_app


def test_root_redirects_to_language(client):
    r = client.get("/", headers={"Accept-Language": "en"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/en/")


def test_unknown_language_is_404(client):
    assert client.get("/fr/").status_code == 404


def test_language_switch_sets_cookie(client):
    r = client.get("/language/en?next=/de/")
    assert r.status_code == 302
    assert "lang=en" in r.headers["Set-Cookie"]
    assert "SameSite=Lax" in r.headers["Set-Cookie"]


def test_switch_rejects_foreign_next(client):
    r = client.get("/language/en?next=https://evil.example/")
    assert r.headers["Location"].endswith("/en/")


def test_switch_rejects_protocol_relative_next(client):
    r = client.get("/language/en?next=//evil.example/")
    assert r.headers["Location"].endswith("/en/")


def test_security_headers(client):
    h = client.get("/en/imprint").headers
    assert "default-src 'self'" in h["Content-Security-Policy"]
    assert h["X-Content-Type-Options"] == "nosniff"


def test_html_lang_follows_language(client):
    assert '<html lang="en"' in client.get("/en/imprint").get_data(as_text=True)
    assert '<html lang="de"' in client.get("/de/imprint").get_data(as_text=True)


def test_production_requires_identity(monkeypatch):
    for name in ("PLATFORM_NAME", "IMPRINT_NAME", "IMPRINT_ADDRESS", "IMPRINT_EMAIL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="PLATFORM_NAME.*IMPRINT_NAME"):
        create_app({"APP_ENV": "production", "DATABASE_URL": "postgresql://x/y"})


def test_health_needs_no_database(client):
    response = client.get("/health")
    assert response.status_code == 200
    expected_env = client.application.config["APP_ENV"]  # "test" inside the test container
    assert response.get_json() == {"status": "ok", "env": expected_env}


def test_health_has_no_language_redirect(client):
    assert client.get("/health").status_code == 200  # not 302 to /de/...


def test_external_urls_follow_forwarded_proto():
    app = create_app({"DATABASE_URL": "postgresql://x/none_test"})
    app.add_url_rule("/_external", "probe", lambda: url_for("views.health", _external=True))
    body = app.test_client().get("/_external", headers={
        "X-Forwarded-Proto": "https", "X-Forwarded-Host": "eerc.example"}).get_data(as_text=True)
    assert body == "https://eerc.example/health"

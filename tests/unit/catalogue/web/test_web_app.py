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


def _production_client(monkeypatch):
    for name in ("PLATFORM_NAME", "IMPRINT_NAME", "IMPRINT_ADDRESS", "IMPRINT_EMAIL"):
        monkeypatch.setenv(name, "x")
    return create_app({"APP_ENV": "production", "DATABASE_URL": "postgresql://x/none_test"}).test_client()


def test_robots_txt(client):
    r = client.get("/robots.txt")
    assert r.status_code == 200 and r.mimetype == "text/plain"
    body = r.get_data(as_text=True)
    assert "User-agent: *" in body
    for path in ("/de/search", "/en/search", "/language/"):
        assert f"Disallow: {path}" in body


def test_robots_txt_is_never_rate_limited():
    app = create_app({"DATABASE_URL": "postgresql://x/none_test", "RATE_LIMIT_DEFAULT": "1 per minute"})
    client = app.test_client()
    assert client.get("/en/imprint").status_code == 200
    assert client.get("/en/imprint").status_code == 429  # the limit is really on
    assert {client.get("/robots.txt").status_code for _ in range(5)} == {200}


def test_hsts_in_production(monkeypatch):
    h = _production_client(monkeypatch).get("/en/imprint").headers
    assert h["Strict-Transport-Security"] == "max-age=31536000"


def test_no_hsts_outside_production(client):
    # Staging runs on a generated azurecontainerapps.io host; no HSTS there.
    staging = create_app({"APP_ENV": "staging", "DATABASE_URL": "postgresql://x/none_test"}).test_client()
    assert "Strict-Transport-Security" not in client.get("/en/imprint").headers
    assert "Strict-Transport-Security" not in staging.get("/en/imprint").headers


def test_language_cookie_secure_in_production(monkeypatch):
    r = _production_client(monkeypatch).get("/language/en?next=/en/")
    assert "Secure" in r.headers["Set-Cookie"]


def test_language_cookie_not_secure_locally(client):
    # Locally the site runs on plain http://localhost; a Secure cookie would be dropped.
    assert "Secure" not in client.get("/language/en?next=/en/").headers["Set-Cookie"]

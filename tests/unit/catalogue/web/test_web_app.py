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


@pytest.fixture
def client_en():
    """The website with only English enabled (CATALOGUE_LANGUAGES=en)."""
    return create_app({"DATABASE_URL": "postgresql://x/none_test", "LANGUAGES": ("en",)}).test_client()


def test_languages_default_to_both(monkeypatch):
    monkeypatch.delenv("CATALOGUE_LANGUAGES", raising=False)
    assert create_app({"DATABASE_URL": "postgresql://x/none_test"}).config["LANGUAGES"] == ("de", "en")


def test_languages_from_env(monkeypatch):
    monkeypatch.setenv("CATALOGUE_LANGUAGES", " en , xx")
    assert create_app({"DATABASE_URL": "postgresql://x/none_test"}).config["LANGUAGES"] == ("en",)


def test_english_only_redirects_german_paths(client_en):
    r = client_en.get("/de/search?q=Caruso&page=2")
    assert r.status_code == 302 and r.headers["Location"] == "/en/search?q=Caruso&page=2"


def test_english_only_unknown_german_path_is_404_after_redirect(client_en):
    r = client_en.get("/de/nonexistent", follow_redirects=True)
    assert r.status_code == 404 and r.request.path == "/en/nonexistent"


def test_english_only_root_ignores_browser_language(client_en):
    r = client_en.get("/", headers={"Accept-Language": "de"})
    assert r.headers["Location"].endswith("/en/")


def test_english_only_hides_switch_and_alternates(client_en):
    html = client_en.get("/en/imprint").get_data(as_text=True)
    assert 'class="lang-switch"' not in html and 'hreflang="de"' not in html


def test_english_only_language_route_goes_to_english(client_en):
    r = client_en.get("/language/de?next=/de/imprint")
    assert r.status_code == 302 and r.headers["Location"] == "/en/imprint"
    assert "lang=de" not in r.headers.get("Set-Cookie", "")


def test_404_page_offers_search_and_start(client):
    r = client.get("/en/nonexistent")
    html = r.get_data(as_text=True)
    assert r.status_code == 404 and "Page not found" in html
    assert "Try the search or go to the start page." in html
    assert '<a href="/en/">' in html


def test_500_page_needs_no_database():
    app = create_app({"DATABASE_URL": "postgresql://x/none_test", "PROPAGATE_EXCEPTIONS": False})

    def boom():
        raise RuntimeError("boom")

    app.add_url_rule("/en/boom", "boom", boom)
    r = app.test_client().get("/en/boom")
    html = r.get_data(as_text=True)
    assert r.status_code == 500 and "Something went wrong" in html
    assert "The page could not be loaded. Please try again in a moment." in html


def test_500_page_in_german():
    app = create_app({"DATABASE_URL": "postgresql://x/none_test", "PROPAGATE_EXCEPTIONS": False})
    app.add_url_rule("/de/boom", "boom", lambda: 1 / 0)
    assert "Etwas ist schiefgelaufen" in app.test_client().get("/de/boom").get_data(as_text=True)

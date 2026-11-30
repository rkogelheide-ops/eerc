import re
from pathlib import Path

CSS = Path(__file__).resolve().parents[4] / "catalogue" / "web" / "static" / "css" / "catalogue.css"


def test_page_has_no_third_party_resources(client):
    html = client.get("/en/").get_data(as_text=True)
    assert "googleapis" not in html and "gstatic" not in html
    # Only resource-loading references count; plain <a href> links are fine.
    assert re.findall(r'\bsrc="(https?://[^"]+)"', html) == []
    assert re.findall(r'<link\b[^>]*\bhref="(https?://[^"]+)"', html) == []
    css = CSS.read_text(encoding="utf-8")
    assert "googleapis" not in css and "gstatic" not in css
    assert re.findall(r"url\(\s*['\"]?https?:", css) == []


def test_skip_link_and_search_field(client):
    html = client.get("/de/").get_data(as_text=True)
    assert 'href="#main"' in html and 'name="q"' in html and 'lang="de"' in html
    assert 'id="main"' in html


def test_hreflang_alternates(client):
    html = client.get("/de/").get_data(as_text=True)
    assert 'hreflang="en" href="/en/"' in html and 'hreflang="de" href="/de/"' in html


def test_german_ui_strings_are_translated(client):
    html = client.get("/de/").get_data(as_text=True)
    assert "Zum Inhalt springen" in html and "Impressum" in html
    html = client.get("/en/").get_data(as_text=True)
    assert "Skip to content" in html and "Imprint" in html


def test_no_inline_styles_or_scripts(client):
    html = client.get("/en/").get_data(as_text=True)
    assert "<style" not in html and " style=" not in html
    assert not re.search(r"<script(?![^>]*\bsrc=)", html)


def test_footer_and_search_endpoints_resolve(client):
    for path in ("sources", "imprint", "privacy", "accessibility"):
        assert client.get(f"/en/{path}").status_code == 200
    assert client.get("/en/search?q=x").status_code == 200

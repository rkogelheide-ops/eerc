from types import SimpleNamespace

from flask import g, render_template_string

IMPORT = '{% from "macros.html" import matrix_chip, status_pill, listen_link, catalogue_link, source_note, pager, row_list with context %}'


def _render(client, body, lang="en", **ctx):
    app = client.application
    with app.test_request_context("/" + lang + "/search?q=x"):
        g.lang = lang
        app.preprocess_request()
        return render_template_string(IMPORT + body, **ctx)


def test_matrix_chip_and_status_pill(client):
    html = _render(client, '{{ matrix_chip("XXB 8238", "Odeon", "large") }}{{ status_pill("candidate") }}{{ status_pill("confirmed") }}{{ status_pill(None) }}')
    assert 'class="mx mx--large" lang="zxx">Mx. XXB 8238 · Odeon' in html
    assert "pill--candidate" in html and "unconfirmed link" in html
    assert "pill--confirmed" in html and "confirmed link" in html
    html = _render(client, '{{ status_pill("candidate") }}', lang="de")
    assert "Zuordnung ungeprüft" in html


def test_links_and_note(client):
    html = _render(client, '{{ listen_link("https://x.example/a") }}|{{ listen_link("https://x.example/a", "on site") }}|{{ catalogue_link("https://x.example/c") }}|{{ source_note("hi") }}')
    assert 'class="listen" href="https://x.example/a" rel="noopener">Listen' in html
    assert "on site" in html and 'class="cat"' in html and '<p class="note">hi</p>' in html


def test_row_list_and_pager(client):
    row = {"year": 1929, "title": "T", "performer": "P", "matrix_raw": "M1", "catalogue_number": "C1",
           "label": "L", "listen_url": "https://x.example/l", "status": "confirmed"}
    page = SimpleNamespace(has_prev=True, has_next=True, number=2)
    html = _render(client, "{{ row_list(rows, 'title') }}{{ pager(page) }}", rows=[row], page=page)
    assert "1929" in html and "Mx. M1" in html and "C1" in html and "Listen" in html
    assert 'rel="prev" href="/en/search?q=x&amp;page=1"' in html
    assert 'rel="next" href="/en/search?q=x&amp;page=3"' in html

import re
from types import SimpleNamespace

from flask import g, render_template_string

IMPORT = '{% from "macros.html" import matrix_chip, listen_link, catalogue_link, source_note, pager, row_list, year_span, kicker, people_list, meta_line with context %}'


def _render(client, body, lang="en", query="q=x", **ctx):
    app = client.application
    with app.test_request_context("/" + lang + "/search?" + query):
        g.lang = lang
        app.preprocess_request()
        return render_template_string(IMPORT + body, **ctx)


def test_matrix_chip(client):
    html = _render(client, '{{ matrix_chip("XXB 8238", "Odeon", "large") }}')
    assert 'class="mx mx--large" lang="zxx">XXB 8238 · Odeon' in html and "mx--uncertain" not in html


def test_uncertain_matrix_chip(client):
    html = _render(client, '{{ matrix_chip("XXB 8238", uncertain=True) }}{{ matrix_chip("Be 1") }}')
    assert html.count("mx--uncertain") == 1
    assert 'title="Reading not based on a researched label scheme"' in html
    assert '<span class="visually-hidden" lang="en">(Reading not based on a researched label scheme)</span>' in html
    html = _render(client, '{{ matrix_chip("X 1", uncertain=True) }}', lang="de")
    assert "Lesart nicht nach recherchiertem Labelschema" in html


def test_links_and_note(client):
    html = _render(client, '{{ listen_link("https://x.example/a") }}|{{ listen_link("https://x.example/a", "on site") }}|{{ catalogue_link("https://x.example/c") }}|{{ source_note("hi") }}')
    assert 'class="listen" href="https://x.example/a" rel="noopener">' in html
    assert "on site" in html and 'class="cat"' in html and '<p class="note">hi</p>' in html


def _row(**kw):
    base = dict(disc_id=7, year_from=1929, year_to=None, title="T", performers=("P1", "P2"),
                matrices=(("M1", False), ("M2", True)), catalog_no="C1", label="L",
                listen_url="https://x.example/l", access_note=None, categories=())
    base.update(kw)
    return SimpleNamespace(**base)


def test_row_list_links_discs(client):
    rows = [_row(), _row(disc_id=8, year_from=None, listen_url=None, matrices=())]
    html = _render(client, "{{ row_list(rows, 'title') }}", rows=rows)
    assert html.count("mx--uncertain") == 1 and "Status" not in html and "pill" not in html
    assert "1929" in html and "P1; P2" in html and "C1" in html and "Listen" in html
    assert 'href="/en/disc/7"' in html and 'href="/en/disc/8"' in html
    assert "M1" in html and "M2" in html
    assert "/recording/" not in html and "/entry/" not in html


def test_year_span(client):
    body = "{% for a, b in spans %}[{{ year_span(a, b) }}]{% endfor %}"
    spans = [(None, None), (1929, None), (1929, 1929), (1930, 1939), (1911, 1937), (1925, 1934)]
    assert _render(client, body, spans=spans) == "[][1929][1929][1930s][1911–1937][1925–1934]"
    assert _render(client, body, lang="de", spans=[(1930, 1939)]) == "[1930er]"


def test_pager(client):
    page = SimpleNamespace(has_previous=True, has_next=True, page=2, last_page=3, total=150)
    html = _render(client, "{{ pager(page) }}", page=page)
    assert 'rel="prev" href="/en/search?q=x&amp;page=1"' in html
    assert 'rel="next" href="/en/search?q=x&amp;page=3"' in html


def test_pager_ignores_url_for_options_in_the_query(client):
    page = SimpleNamespace(has_previous=False, has_next=True, page=1, last_page=2, total=60)
    html = _render(client, "{{ pager(page) }}", query="q=x&_external=1&_scheme=javascript&_anchor=a", page=page)
    assert 'rel="next" href="/en/search?q=x&amp;page=2"' in html


def test_pager_past_the_end_links_to_the_last_page_only(client):
    page = SimpleNamespace(has_previous=True, has_next=False, page=9, last_page=2, total=60)
    html = _render(client, "{{ pager(page) }}", page=page)
    assert 'href="/en/search?q=x&amp;page=2"' in html and "Previous" not in html
    empty = SimpleNamespace(has_previous=True, has_next=False, page=9, last_page=1, total=0)
    assert "href" not in _render(client, "{{ pager(page) }}", page=empty)


def test_kicker_names_type_and_facts(client):
    html = _render(client, '{{ kicker("record", "Electrola 32-4827") }}')
    assert 'class="kicker"' in html and "icon--record" in html
    assert re.search(r'class="type type--record"[^>]*>.*?Record\s*</a>', html, re.S)
    assert "· Electrola 32-4827" in html
    assert "·" not in _render(client, '{{ kicker("recording") }}')
    assert "&lt;b&gt;" in _render(client, '{{ kicker("record", "<b>") }}')


def test_people_list_has_roles_and_no_sources(client):
    entries = [{"name": "Beniamino Gigli", "person_id": 7, "labels": ["Tenor"], "sources": ["slub"],
                "raw": ["Interpret, Tenor"]}]
    html = _render(client, "{{ people_list(entries) }}", entries=entries)
    assert '<dl class="people">' in html and "<dt>" in html and "<dd>" in html
    assert 'href="/en/person/7"' in html and 'title="Interpret, Tenor"' in html and ">Tenor</span>" in html
    assert "slub" not in html


def test_meta_line_limits_entries(client):
    entries = [{"name": n, "person_id": None, "labels": ["Tenor"], "sources": [], "raw": []}
               for n in ("A1", "B2", "C3", "D4")]
    html = _render(client, "{{ meta_line(entries) }}", entries=entries)
    assert 'class="meta"' in html and "<b>A1</b>, Tenor · B2, Tenor · C3, Tenor" in html and "D4" not in html
    assert _render(client, "{{ meta_line([]) }}").strip() == ""


def test_listen_link_button_and_note_variant(client):
    html = _render(client, '{{ listen_link("https://x.example/a") }}')
    assert 'class="listen"' in html and re.search(r'<svg[^>]*aria-hidden="true"', html)
    noted = _render(client, '{{ listen_link("https://x.example/a", "on site") }}')
    assert 'class="listen"' not in noted and 'class="access-note"' in noted

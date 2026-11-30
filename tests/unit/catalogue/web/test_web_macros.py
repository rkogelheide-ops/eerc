from types import SimpleNamespace

from flask import g, render_template_string

IMPORT = '{% from "macros.html" import matrix_chip, listen_link, catalogue_link, source_note, pager, row_list with context %}'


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
    assert 'class="listen" href="https://x.example/a" rel="noopener">Listen' in html
    assert "on site" in html and 'class="cat"' in html and '<p class="note">hi</p>' in html


def _row(**kw):
    base = dict(recording_id=7, source_code="slub", external_id="e/1", year_from=1929, date_text=None,
                title="T", performers=("P1", "P2"), matrix_raw="M1", catalog_no="C1", label="L",
                listen_url="https://x.example/l", access_note=None, matrix_uncertain=False, categories=())
    base.update(kw)
    return SimpleNamespace(**base)


def test_row_list_linked_and_unlinked(client):
    rows = [_row(), _row(recording_id=None, year_from=None, date_text="um 1930", listen_url=None,
                         matrix_uncertain=True)]
    html = _render(client, "{{ row_list(rows, 'title') }}", rows=rows)
    assert html.count("mx--uncertain") == 1 and "Status" not in html and "pill" not in html
    assert "1929" in html and "um 1930" in html and "P1; P2" in html and "C1" in html and "Listen" in html
    assert 'href="/en/recording/7"' in html
    assert 'href="/en/entry/slub/e/1"' in html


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

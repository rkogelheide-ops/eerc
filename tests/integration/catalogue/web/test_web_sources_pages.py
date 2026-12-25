# Start page, sources page and legal pages; source counts and their cache.

import os
import re
from datetime import date

import pytest

from babel.dates import format_date

from catalogue.web import create_app
from catalogue.web.queries import sources as sources_queries
from catalogue.web.queries.sources import catalogue_counts, list_sources
from tests.catalogue_web_data import add_statement, closed_source, load_fixtures

PLACEHOLDER = "[to be filled before going live]"


def _app(**config):
    return create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"], **config})


def _finished_import(conn, code):
    """A finished import_run row for the source: a build writes none (stage A has no runs, #234),
    so the date the page shows comes from a hand-made row. Production lacks that date after a
    rebuild: #342."""
    conn.execute("insert into import_run (source_id, finished_at, status)"
                 " select id, now(), 'done' from source where code = %s", (code,))
    conn.commit()


def _import_date(conn, code):
    return conn.execute(
        "select max(r.finished_at::date) d from import_run r join source s on s.id = r.source_id"
        " where s.code = %s and r.status = 'done'", (code,)).fetchone()["d"]


def test_start_page_shows_the_four_sources_and_not_closed(web, catalogue_db):
    load_fixtures(catalogue_db)
    add_statement(catalogue_db, source=closed_source(catalogue_db), external_id="c1", title="Hidden")
    html = web.get("/en/").get_data(as_text=True)
    # The showcase quotes the source names too, so look at the table rows.
    for name in ("SLUB Dresden", "Deutsche Nationalbibliothek", "Bibliothèque nationale de France", "Discogs"):
        assert f'<th scope="row">{name}' in html
    assert "Closed Archive" not in html
    assert "Library holdings" in html and "Discography" in html
    assert "Based on what the sources record" not in html
    assert 'name="q"' in html and 'action="/en/search"' in html


def test_start_page_shows_claim_showcase_and_what_is_coming(web, catalogue_db):
    html = web.get("/en/").get_data(as_text=True)
    assert "The history of recorded music. Normalized." in html
    # The showcase links to a search for its matrix, which stays in the page's language.
    assert 'href="/en/search?q=2EA+5256"' in html
    assert "Coming next" in html and "not available yet" in html


def test_start_page_explains_what_normalization_costs(web, catalogue_db):
    html = web.get("/en/").get_data(as_text=True)
    assert 'id="h-costs"' in html and "What normalization costs" in html
    # The section names the loss with the showcase's own example and says what AI does.
    for heading in ("What is lost", "What is gained", "How it works", "What AI does"):
        assert f">{heading}</h3>" in html
    assert "The II is the take" in html
    # It follows the showcase, before the catalogue contents.
    assert html.index('id="h-showcase"') < html.index('id="h-costs"') < html.index('id="h-contents"')
    de = web.get("/de/").get_data(as_text=True)
    assert "Was Normalisierung kostet" in de and "Was verloren geht" in de


def test_start_page_names_no_number_of_catalogues_and_marks_the_record_title(web, catalogue_db):
    # #191: the count of sources goes stale with every new source; #141: Discogs quotes the disc's title.
    en = web.get("/en/").get_data(as_text=True)
    assert "One search across library and discography catalogues" in en and "four catalogues" not in en
    assert "Title of the whole record, both sides" in en
    de = web.get("/de/").get_data(as_text=True)
    assert "Eine Suche über Bibliotheks- und Diskografie-Kataloge" in de and "vier Kataloge" not in de
    assert "Titel des ganzen Tonträgers, beide Seiten" in de


def test_start_page_is_german_and_has_one_search_form_id(web, catalogue_db):
    load_fixtures(catalogue_db)
    html = web.get("/de/").get_data(as_text=True)
    assert "Bibliotheksbestand" in html and "Eine Aufnahme, vier Quellen" in html
    # The claim stays English.
    assert "The history of recorded music. Normalized." in html
    assert html.count('id="q"') <= 1


def test_start_page_counts_discs(web, catalogue_db):
    sources_queries.clear_cache()
    add_statement(catalogue_db, external_id="two", matrix_raw="Be 1", recording_key="lindstrom|BE|1|")
    add_statement(catalogue_db, external_id="two", matrix_raw="Be 2", recording_key="lindstrom|BE|2|")
    add_statement(catalogue_db, source="bnf", external_id="loose", recording_key=None, matrix_raw="")
    assert catalogue_counts(catalogue_db)["discs"] == 2
    assert "2 records" in web.get("/en/").get_data(as_text=True)
    sources_queries.clear_cache()
    assert "2 Tonträger" in web.get("/de/").get_data(as_text=True)


def test_start_page_without_data_still_renders(web, catalogue_db):
    assert web.get("/en/").status_code == 200


def test_sources_page_attribution_with_date_and_licence(web, catalogue_db):
    load_fixtures(catalogue_db)
    _finished_import(catalogue_db, "bnf")
    today = _import_date(catalogue_db, "bnf")
    html = web.get("/en/sources").get_data(as_text=True)
    assert f"Source : Bibliothèque nationale de France, {format_date(today, locale='en')}" in html
    assert "Licence Ouverte 2.0" in html and "CC BY 4.0" in html
    assert "Closed Archive" not in html
    german = web.get("/de/sources").get_data(as_text=True)
    assert f"Source : Bibliothèque nationale de France, {format_date(today, locale='de')}" in german
    assert "/recording/" in html  # how to cite: neutral URL form


def test_sources_page_names_platform_for_attribution(catalogue_db):
    load_fixtures(catalogue_db)
    html = _app(PLATFORM_NAME="Testplatform").test_client().get("/en/sources").get_data(as_text=True)
    assert "Testplatform" in html


def test_list_sources_publishable_only_with_counts(catalogue_db):
    load_fixtures(catalogue_db)
    _finished_import(catalogue_db, "bnf")
    add_statement(catalogue_db, source=closed_source(catalogue_db), external_id="c1")
    infos = list_sources(catalogue_db)
    assert {i.code for i in infos} == {"slub", "dnb", "bnf", "discogs", "sbn"}
    bnf = next(i for i in infos if i.code == "bnf")
    assert bnf.attribution == "Source : Bibliothèque nationale de France"
    assert bnf.kind == "holding" and bnf.n_statements > 0
    assert bnf.last_import == _import_date(catalogue_db, "bnf")
    assert isinstance(bnf.last_import, date)


def test_counts_exclude_withdrawn_and_closed(catalogue_db):
    sources_queries.clear_cache()
    add_statement(catalogue_db, external_id="a1", recording_key="lindstrom|BE|1|",
                  copy={"institution": "X", "digitised": True, "listen_url": "https://x.example/1"})
    add_statement(catalogue_db, external_id="w1", recording_key="lindstrom|BE|2|", withdrawn=True,
                  copy={"institution": "X", "digitised": True, "listen_url": "https://x.example/2"})
    catalogue_db.execute("update source_record set withdrawn_at = now() where external_id = 'w1'")
    add_statement(catalogue_db, source=closed_source(catalogue_db), external_id="c1", recording_key="lindstrom|BE|3|")
    catalogue_db.commit()
    assert catalogue_counts(catalogue_db) == {"recordings": 1, "discs": 1, "statements": 1, "copies": 1,
                                              "digitised": 1, "listenable": 1}
    dnb = next(i for i in list_sources(catalogue_db) if i.code == "dnb")
    assert (dnb.n_statements, dnb.n_digitised) == (1, 1)


def test_counts_are_cached_and_create_app_clears_the_cache(catalogue_db):
    sources_queries.clear_cache()
    add_statement(catalogue_db, external_id="a1")
    assert catalogue_counts(catalogue_db)["statements"] == 1
    add_statement(catalogue_db, external_id="a2", recording_key="lindstrom|BE|9|")
    assert catalogue_counts(catalogue_db)["statements"] == 1
    _app()
    assert catalogue_counts(catalogue_db)["statements"] == 2


def test_imprint_shows_configuration_with_line_breaks():
    app = _app(IMPRINT_NAME="Erika Muster", IMPRINT_ADDRESS="Musterweg 1\n12345 Musterstadt",
               IMPRINT_EMAIL="erika@example.org")
    html = app.test_client().get("/en/imprint").get_data(as_text=True)
    assert "Erika Muster" in html and "Musterweg 1<br>" in html and "12345 Musterstadt" in html
    assert "mailto:erika@example.org" in html
    assert PLACEHOLDER not in html


def test_imprint_without_configuration_shows_placeholder(monkeypatch):
    for name in ("IMPRINT_NAME", "IMPRINT_ADDRESS", "IMPRINT_EMAIL"):
        monkeypatch.delenv(name, raising=False)
    html = _app().test_client().get("/en/imprint").get_data(as_text=True)
    assert PLACEHOLDER in html
    assert "Example Operator" not in html
    assert "[vor der Veröffentlichung auszufüllen]" in _app().test_client().get("/de/imprint").get_data(as_text=True)


def test_privacy_page_statements_without_draft_marker():
    client = _app().test_client()
    html = client.get("/en/privacy").get_data(as_text=True)
    assert "draft, legal review pending" not in html
    for phrase in ("analytics", "cookie", "Azure"):
        assert phrase in html
    german = client.get("/de/privacy").get_data(as_text=True)
    assert "Entwurf, rechtliche Prüfung ausstehend" not in german and "Analyse" in german


def test_privacy_page_names_every_processing():
    # #176: what the site and its providers really process (after #301).
    client = _app().test_client()
    html = client.get("/en/privacy").get_data(as_text=True)
    for phrase in ("Cloudflare", "Data Privacy Framework", "__cf_bm", "cf_clearance",
                   "The IP address and the browser identification are not stored",
                   "at most one minute", "database server", "after 30 days", "forwarded by Cloudflare"):
        assert phrase in html, phrase
    assert "the browser type and the IP address" not in html
    german = client.get("/de/privacy").get_data(as_text=True)
    for phrase in ("Auslieferung über Cloudflare", "Schutz vor Überlastung",
                   "Protokoll des Datenbankservers", "nicht gespeichert"):
        assert phrase in german, phrase


def test_accessibility_page_target_and_contact():
    app = _app(IMPRINT_EMAIL="erika@example.org")
    html = app.test_client().get("/en/accessibility").get_data(as_text=True)
    assert "WCAG 2.2" in html and "mailto:erika@example.org" in html
    assert "WCAG 2.2" in app.test_client().get("/de/accessibility").get_data(as_text=True)


def test_start_page_uses_stored_figures(catalogue_db):
    from catalogue.figures import refresh_figures
    add_statement(catalogue_db, external_id="snap-1")
    refresh_figures(catalogue_db)
    add_statement(catalogue_db, external_id="snap-2", matrix_raw="Be 7124", recording_key="lindstrom|BE|7124|")
    sources_queries.clear_cache()
    # The snapshot is what the pipeline stored, not the live state.
    assert catalogue_counts(catalogue_db)["statements"] == 1


def test_web_connection_has_statement_timeout(web):
    from catalogue.web import create_app, get_db
    app = create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"], "STATEMENT_TIMEOUT_MS": "1234"})
    with app.app_context():
        assert get_db().execute("show statement_timeout").fetchone()["statement_timeout"] == "1234ms"


def _visible_words(html: str) -> str:
    html = re.sub(r"<script\b.*?</script>", " ", html, flags=re.S)
    return re.sub(r"https?://\S+", " ", re.sub(r"<[^>]+>", " ", html))


@pytest.mark.parametrize("path", ["/en/", "/en/sources", "/en/imprint", "/en/accessibility", "/en/privacy"])
def test_site_pages_use_record_terminology(web, catalogue_db, path):
    load_fixtures(catalogue_db)
    text = _visible_words(web.get(path).get_data(as_text=True))
    assert not re.search(r"\bdiscs?\b", text, re.I)
    assert not re.search(r"\b(source|person) records?\b(?! (?:them|it)\b)|\brecords? there\b|records behind", text, re.I)


def test_start_page_counts_sides_described(web, catalogue_db):
    load_fixtures(catalogue_db)
    assert "Sides described" in web.get("/en/").get_data(as_text=True)
    assert "Beschriebene Seiten" in web.get("/de/").get_data(as_text=True)


def test_sources_page_credits_ddb_for_slub(web, catalogue_db):
    sources_queries.clear_cache()
    html = _app().test_client().get("/en/sources").get_data(as_text=True)
    assert "Powered by" in html and "Deutsche Digitale Bibliothek</a>" in html

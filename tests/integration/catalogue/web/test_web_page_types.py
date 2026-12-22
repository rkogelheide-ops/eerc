# Page type markers: a label (symbol + type word) above the title says which kind of
# page this is (record, recording, person) and links to the glossary on the sources page.

import re

from tests.catalogue_web_data import add_person, add_statement, disc_of


def _label(html: str, kind: str) -> str:
    """The type label element of the page, or "" if there is none."""
    m = re.search(rf'<a class="type type--{kind}"[^>]*>.*?</a>', html, re.S)
    return m.group(0) if m else ""


def test_record_page_shows_type_label_instead_of_level_line(web, catalogue_db):
    add_statement(catalogue_db, external_id="r1")
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'r1')}").get_data(as_text=True)
    label = _label(html, "record")
    assert "Record" in label and 'href="/en/sources#term-record"' in label
    assert 'class="level"' not in html and "Each side holds" not in html


def test_recording_and_person_labels_in_german(web, catalogue_db):
    pid = add_person(catalogue_db, "Tauber, Richard")
    rid, _ = add_statement(catalogue_db, external_id="r2", credits=(("Richard Tauber", "Interpret", pid),))
    assert "Aufnahme" in _label(web.get(f"/de/recording/{rid}").get_data(as_text=True), "recording")
    assert "Person" in _label(web.get(f"/de/person/{pid}").get_data(as_text=True), "person")


def test_label_on_pages_without_public_statements(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="w", withdrawn=True)
    assert _label(web.get(f"/en/recording/{rid}").get_data(as_text=True), "recording")
    disc = disc_of(catalogue_db, "dnb", "w")
    assert _label(web.get(f"/en/disc/{disc}").get_data(as_text=True), "record")


def test_label_icon_is_hidden_from_screen_readers(web, catalogue_db):
    add_statement(catalogue_db, external_id="r3")
    label = _label(web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'r3')}").get_data(as_text=True), "record")
    svgs = re.findall(r"<svg[^>]*>", label)
    assert svgs and all('aria-hidden="true"' in s for s in svgs)


def test_sources_page_has_glossary(web, catalogue_db):
    for lang in ("en", "de"):
        html = web.get(f"/{lang}/sources").get_data(as_text=True)
        for kind in ("record", "recording", "person"):
            assert f'id="term-{kind}"' in html, (lang, kind)
    en = web.get("/en/sources").get_data(as_text=True)
    record = en.split('id="term-record"', 1)[1].split("</dd>", 1)[0]
    assert "gramophone record" in record and "cylinder" in record and "side" not in record
    de = web.get("/de/sources").get_data(as_text=True)
    assert "Tonträger" in de and "Phonographenwalze" in de


# --- Symbols on links and list headings ----------------------------------------

def _heading(html: str, heading_id: str) -> str:
    return html.split(f'id="{heading_id}"', 1)[1].split("</h2>", 1)[0]


def _section(html: str, heading_id: str) -> str:
    return html.split(f'id="{heading_id}"', 1)[1].split("</section>", 1)[0]


def test_recording_page_marks_links_and_headings(web, catalogue_db):
    pid = add_person(catalogue_db, "Tauber, Richard")
    rid, _ = add_statement(catalogue_db, external_id="s1", catalog_no="O-1",
                           credits=(("Richard Tauber", "Interpret", pid),))
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    issued = _section(html, "h-issued")
    assert "icon--record" in _heading(html, "h-issued") and '<a href="/en/disc/' in issued
    assert "icon--person" in _heading(html, "h-people")
    assert "<svg" not in html.split('id="h-people"', 1)[1].split("</dl>", 1)[0].split("</h2>", 1)[1]


def test_record_person_and_search_headings(web, catalogue_db):
    pid = add_person(catalogue_db, "Tauber, Richard")
    add_statement(catalogue_db, external_id="s2", credits=(("Richard Tauber", "Interpret", pid),))
    disc = disc_of(catalogue_db, "dnb", "s2")
    assert "icon--recording" in _heading(web.get(f"/en/disc/{disc}").get_data(as_text=True), "h-sides")
    assert "icon--record" in _heading(web.get(f"/en/person/{pid}").get_data(as_text=True), "h-discs")
    search = web.get("/en/search?q=Tauber").get_data(as_text=True)
    assert "icon--person" in _heading(search, "h-persons")
    assert "icon--record" in _heading(search, "h-discs")


def test_ensemble_page_kicker_says_ensemble(web, catalogue_db):
    pid = add_person(catalogue_db, "Berliner Philharmoniker", kind="ensemble")
    add_statement(catalogue_db, external_id="e1", credits=(("Berliner Philharmoniker", "Orchester", pid, "ensemble"),))
    en = _label(web.get(f"/en/person/{pid}").get_data(as_text=True), "ensemble")
    assert "Ensemble" in en and 'href="/en/sources#term-ensemble"' in en
    assert "Ensemble" in _label(web.get(f"/de/person/{pid}").get_data(as_text=True), "ensemble")


def test_glossary_explains_ensemble(web, catalogue_db):
    en = web.get("/en/sources").get_data(as_text=True)
    assert 'id="term-ensemble"' in en
    assert "An orchestra, choir, band or other group the sources credit on a record." in en
    de = web.get("/de/sources").get_data(as_text=True)
    assert "Ein Orchester, Chor, eine Band oder eine andere Gruppe, die die Quellen auf einem Tonträger nennen." in de

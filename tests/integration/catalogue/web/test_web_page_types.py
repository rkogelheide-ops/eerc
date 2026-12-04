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

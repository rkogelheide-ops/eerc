# Search: exact matrix and catalogue numbers, fuzzy matches, persons, filters, matrix shortcut.

from catalogue.matrix import normalize_matrix
from catalogue.web.model import SearchFilters
from catalogue.web.queries.search import search
from catalogue.web.search_input import parse_query
from tests.catalogue_web_data import add_person, add_statement, closed_source, load_fixtures, person_id

ODEON_KEY = normalize_matrix("Odeon", "xxB 8238").key


def _search(conn, text, **filters):
    return search(conn, parse_query(text), SearchFilters(**filters))


def _recording_ids(results):
    return [row.recording_id for row in results.recordings.items]


def test_exact_matrix_redirects(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="m1", matrix_raw="xxB 8238", recording_key=ODEON_KEY)
    assert _search(catalogue_db, "Odeon xxB 8238").redirect_to == rid
    assert _search(catalogue_db, "xxB 8238").redirect_to == rid
    response = web.get("/en/search?q=Odeon+xxB+8238")
    assert response.status_code == 302 and response.headers["Location"].endswith(f"/en/recording/{rid}")


def test_filter_prevents_redirect(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="m1", matrix_raw="xxB 8238", recording_key=ODEON_KEY)
    family = normalize_matrix("Odeon", "xxB 8238").family
    results = _search(catalogue_db, "Odeon xxB 8238", family=family)
    assert results.redirect_to is None and _recording_ids(results) == [rid]
    assert web.get(f"/en/search?q=Odeon+xxB+8238&label={family}").status_code == 200


def test_old_confirmed_parameter_is_ignored(web, catalogue_db):   # Review Focus 5
    rid, _ = add_statement(catalogue_db, external_id="m1", title="Lied", link_status="candidate")
    add_statement(catalogue_db, external_id="m2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|", title="Lied")
    html = web.get("/en/search?q=Lied&confirmed=1").get_data(as_text=True)
    assert f"/en/recording/{rid}" in html


def test_same_catalogue_number_lists_both(web, catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="c1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                         catalog_no="O-2181")
    b, _ = add_statement(catalogue_db, external_id="c2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                         catalog_no="O 2181")
    results = _search(catalogue_db, "Odeon O-2181")
    assert results.redirect_to is None and sorted(_recording_ids(results)) == sorted([a, b])
    assert results.recordings.total == 2
    html = web.get("/en/search?q=Odeon+O-2181").get_data(as_text=True)
    assert f"/en/recording/{a}" in html and f"/en/recording/{b}" in html


def test_exact_matches_rank_before_fuzzy(catalogue_db):
    fuzzy, _ = add_statement(catalogue_db, external_id="f", matrix_raw="xxB 82381", recording_key="lindstrom|B|82381|",
                             year_from=1900)
    exact, _ = add_statement(catalogue_db, external_id="e", matrix_raw="xxB 8238", recording_key=ODEON_KEY,
                             year_from=1930)
    add_statement(catalogue_db, external_id="e2", matrix_raw="Be 3", recording_key="lindstrom|BE|3|",
                  catalog_no="xxB 8238")  # second exact recording via catalogue number: no redirect
    results = _search(catalogue_db, "Odeon xxB 8238")
    assert results.redirect_to is None
    ids = _recording_ids(results)
    assert ids.index(exact) < ids.index(fuzzy)


def test_title_words(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="t1", title="Vier Worte")
    assert _recording_ids(_search(catalogue_db, "vier worte")) == [rid]


def test_title_without_accents(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="t1", title="Das Mädchen")
    assert _recording_ids(_search(catalogue_db, "Madchen")) == [rid]


def test_name_as_credited(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="n1", title="X", credits=(("Sung by Leo Slezak", None, None),))
    results = _search(catalogue_db, "Slezak")
    assert _recording_ids(results) == [rid]
    assert results.recordings.items[0].performers == ("Sung by Leo Slezak",)


def test_person_tauber(web, catalogue_db):
    load_fixtures(catalogue_db)
    pid = person_id(catalogue_db, gnd="118620967")
    results = _search(catalogue_db, "Tauber")
    hit = next(p for p in results.persons if p.id == pid)
    assert hit.name == "Tauber, Richard" and hit.name_source is None and hit.n_credits > 0
    html = web.get("/en/search?q=Tauber").get_data(as_text=True)
    assert f'/en/person/{pid}">Tauber, Richard</a>' in html   # not known to be a GND name
    catalogue_db.execute("update person set name_source = 'gnd' where id = %s", (pid,))
    catalogue_db.commit()
    html = web.get("/en/search?q=Tauber").get_data(as_text=True)
    assert f'/en/person/{pid}">Richard Tauber</a>' in html


def test_person_without_public_credits_is_hidden(catalogue_db):
    closed = closed_source(catalogue_db)
    pid = add_person(catalogue_db, "Hidden, Person")
    add_statement(catalogue_db, source=closed, external_id="h", credits=(("Hidden", None, pid),))
    assert _search(catalogue_db, "Hidden").persons == ()


def test_unlinked_statement_in_entries(web, catalogue_db):
    _, mid = add_statement(catalogue_db, external_id="u1", recording_key=None, title="Lose Blätter")
    results = _search(catalogue_db, "Lose Blätter")
    assert results.recordings.total == 0 and results.entries.total == 1
    (row,) = results.entries.items
    assert row.recording_id is None and row.source_code == "dnb" and row.external_id == "u1" and row.matrix_uncertain is False
    assert "/en/entry/dnb/u1" in web.get("/en/search?q=Lose+Bl%C3%A4tter").get_data(as_text=True)


def test_wildcards_match_literally(catalogue_db):
    add_statement(catalogue_db, external_id="w1", title="Vier Worte", catalog_no="O 1",
                  credits=(("Tauber", None, None),))
    add_person(catalogue_db, "Tauber, Richard")
    for text in ("%", "_", "\\", "%%", "a%", "1_", "%%%", "\\\\\\", "...", "a b"):
        results = _search(catalogue_db, text)
        assert results.recordings.total == 0 and results.entries.total == 0, text


def test_search_hides_unpublished(catalogue_db):
    closed = closed_source(catalogue_db)
    add_statement(catalogue_db, source=closed, external_id="x1", matrix_raw="xxB 8238", recording_key=ODEON_KEY,
                  title="Geheim")
    add_statement(catalogue_db, external_id="x2", matrix_raw="Be 9", recording_key="lindstrom|BE|9|",
                  title="Geheim", withdrawn=True)
    for text in ("Odeon xxB 8238", "Geheim"):
        results = _search(catalogue_db, text)
        assert results.redirect_to is None and results.recordings.total == 0 and results.entries.total == 0


def test_listen_filter(web, catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="l1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                         title="Lied", copy={"institution": "SLUB", "listen_url": "https://example.org/a"})
    add_statement(catalogue_db, external_id="l2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  title="Lied", copy={"institution": "SLUB", "listen_url": "https://example.org/b",
                                      "access_note": "reading room only"})
    add_statement(catalogue_db, external_id="l3", matrix_raw="Be 3", recording_key="lindstrom|BE|3|", title="Lied")
    assert len(_recording_ids(_search(catalogue_db, "Lied"))) == 3
    assert _recording_ids(_search(catalogue_db, "Lied", listenable=True)) == [a]
    html = web.get("/en/search?q=Lied&listen=1").get_data(as_text=True)
    assert f"/en/recording/{a}" in html and "example.org/b" not in html


def test_period_filter(web, catalogue_db):
    early, _ = add_statement(catalogue_db, external_id="p1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                             title="Lied", year_from=1905, year_to=1908)
    late, _ = add_statement(catalogue_db, external_id="p2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                            title="Lied", year_from=1928)
    add_statement(catalogue_db, external_id="p3", matrix_raw="Be 3", recording_key="lindstrom|BE|3|", title="Lied")
    assert _recording_ids(_search(catalogue_db, "Lied", year_from=1907, year_to=1910)) == [early]
    assert _recording_ids(_search(catalogue_db, "Lied", year_from=1920)) == [late]
    assert _recording_ids(_search(catalogue_db, "Lied", year_to=1906)) == [early]
    html = web.get("/en/search?q=Lied&from=1920&to=1930").get_data(as_text=True)
    assert f"/en/recording/{late}" in html and f"/en/recording/{early}" not in html


def test_label_filter(catalogue_db):
    odeon, _ = add_statement(catalogue_db, external_id="f1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                             title="Lied")
    gram, _ = add_statement(catalogue_db, external_id="f2", matrix_raw="2181h", label="G&T",
                            recording_key="gramophone||2181|h", title="Lied", link_status="candidate")
    _, mid = add_statement(catalogue_db, external_id="f3", recording_key=None, label="Gramophone", title="Lied")
    results = _search(catalogue_db, "Lied", family="gramophone")
    assert _recording_ids(results) == [gram] and results.entries.total == 1
    assert set(_recording_ids(_search(catalogue_db, "Lied"))) == {odeon, gram}


def test_row_carries_the_anchors_matrix_reading(catalogue_db):   # Review Focus 3
    rid, _ = add_statement(catalogue_db, external_id="s1", title="Lied", matrix_uncertain=True)
    add_statement(catalogue_db, source="discogs", external_id="s2", title="Lied")
    (row,) = _search(catalogue_db, "Lied").recordings.items
    assert row.recording_id == rid and row.matrix_uncertain is True and row.source_code == "dnb"
    add_statement(catalogue_db, source="discogs", external_id="s3", matrix_raw="Be 9", title="Lied",
                  recording_key="lindstrom|BE|9|", matrix_uncertain=True)
    add_statement(catalogue_db, external_id="s4", matrix_raw="Be 9", title="Lied", recording_key="lindstrom|BE|9|")
    row = next(r for r in _search(catalogue_db, "Lied").recordings.items if r.recording_id != rid)
    assert row.source_code == "dnb" and row.matrix_uncertain is False


def test_pagination(web, catalogue_db):
    for i in range(55):
        add_statement(catalogue_db, external_id=f"g{i}", matrix_raw=f"Be {i + 1}",
                      recording_key=f"lindstrom|BE|{i + 1}|", title="Lied", year_from=1900 + i)
    p1 = search(catalogue_db, parse_query("Lied"), SearchFilters())
    p2 = search(catalogue_db, parse_query("Lied"), SearchFilters(), page=2)
    assert p1.recordings.total == 55 and len(p1.recordings.items) == 50 and len(p2.recordings.items) == 5
    assert p1.recordings.items[0].year_from == 1900
    assert 'href="/en/search?q=Lied&amp;page=2"' in web.get("/en/search?q=Lied").get_data(as_text=True)


def test_empty_text_gives_empty_results(catalogue_db):
    results = _search(catalogue_db, "  ")
    assert results.persons == () and results.recordings.total == 0 and results.entries.total == 0


def test_no_results_page(web, catalogue_db):
    html = web.get("/en/search?q=Nichtsda").get_data(as_text=True)
    assert "No results" in html
    html = web.get("/de/search?q=Nichtsda").get_data(as_text=True)
    assert "Keine Treffer" in html


def test_language_switch_keeps_the_query(web, catalogue_db):
    html = web.get("/de/search?q=Vier+Worte&listen=1").get_data(as_text=True)
    # The alternate link in <head> goes straight to the page; the switch goes through /language/.
    assert 'rel="alternate" hreflang="en" href="/en/search?q=Vier+Worte&amp;listen=1"' in html
    assert "/language/en?next=/en/search?q%3DVier%2BWorte%26listen%3D1" in html


def test_language_switch_sets_the_cookie_used_by_neutral_urls(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a")
    r = web.get("/language/de?next=/de/recording/%d" % rid)
    assert r.status_code == 302 and "lang=de" in r.headers["Set-Cookie"]
    r = web.get(f"/recording/{rid}", headers={"Accept-Language": "en"})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/de/recording/{rid}")


def test_language_switch_round_trips_the_query(web, catalogue_db):
    r = web.get("/language/en?next=/en/search?q%3DVier%2BWorte%26listen%3D1")
    assert r.status_code == 302 and r.headers["Location"] == "/en/search?q=Vier+Worte&listen=1"


def test_person_count_shows_the_cap(web, catalogue_db):
    for i in range(22):
        pid = add_person(catalogue_db, f"Sangerin, Anna {i:02d}")
        add_statement(catalogue_db, external_id=f"n{i}", matrix_raw=f"Be {i + 1}",
                      recording_key=f"lindstrom|BE|{i + 1}|", credits=(("Anna", "Vocals", pid),))
    html = web.get("/en/search?q=Sangerin+Anna").get_data(as_text=True)
    assert "Persons (20+)" in html
    add_statement(catalogue_db, external_id="x", matrix_raw="Be 99", recording_key="lindstrom|BE|99|",
                  credits=(("Zzyzx", "Vocals", add_person(catalogue_db, "Zzyzx, Quentin")),))
    assert "Persons (1)" in web.get("/en/search?q=Zzyzx").get_data(as_text=True)


def test_truncation_note_states_the_limit(web, catalogue_db, monkeypatch):
    monkeypatch.setattr("catalogue.web.queries.search.MAX_HITS", 2)
    for i in range(4):
        add_statement(catalogue_db, external_id=f"t{i}", matrix_raw=f"Be {i + 1}",
                      recording_key=f"lindstrom|BE|{i + 1}|", title="Lied")
    html = web.get("/en/search?q=Lied").get_data(as_text=True)
    assert "Only the first 2 matches of each kind are counted" in html
    assert "Es werden nur die ersten 2 Treffer" in web.get("/de/search?q=Lied").get_data(as_text=True)


def test_page_past_the_end_links_back_to_the_last_page(web, catalogue_db):
    for i in range(55):
        add_statement(catalogue_db, external_id=f"g{i}", matrix_raw=f"Be {i + 1}",
                      recording_key=f"lindstrom|BE|{i + 1}|", title="Lied")
    html = web.get("/en/search?q=Lied&page=9").get_data(as_text=True)
    assert 'href="/en/search?q=Lied&amp;page=2"' in html and "Back to the last page" in html
    assert "Previous" not in html


def test_matrix_shortcut(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="m1", matrix_raw="xxB 8238", recording_key=ODEON_KEY)
    response = web.get("/matrix/odeon/xxB%208238", headers={"Accept-Language": "en"})
    assert response.status_code == 302 and response.headers["Location"].endswith(f"/en/recording/{rid}")


def test_matrix_shortcut_alias_and_slug(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="m2", matrix_raw="2181h", label="G&T",
                           recording_key=normalize_matrix("G&T", "2181h").key)
    assert web.get("/matrix/gt/2181h").headers["Location"].endswith(f"/de/recording/{rid}")
    hmv = web.get("/matrix/his-masters-voice/2181h")
    assert hmv.status_code == 302 and hmv.headers["Location"].endswith(f"/de/recording/{rid}")


def test_matrix_shortcut_unknown_goes_to_search(web, catalogue_db):
    response = web.get("/matrix/odeon/xxB%209999", headers={"Accept-Language": "en"})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/en/search?q=odeon+xxB+9999")


def test_matrix_shortcut_hides_closed_recordings(web, catalogue_db):
    closed = closed_source(catalogue_db)
    add_statement(catalogue_db, source=closed, external_id="m3", matrix_raw="xxB 8238", recording_key=ODEON_KEY)
    response = web.get("/matrix/odeon/xxB%208238", headers={"Accept-Language": "en"})
    assert response.status_code == 302 and "/en/search?q=" in response.headers["Location"]


def test_search_view_survives_odd_arguments(web, catalogue_db):
    load_fixtures(catalogue_db)
    for query in ("q=Tauber&page=999", "q=Tauber&page=-1", "q=Tauber&page=" + "9" * 5000,
                  "q=" + "a" * 5000, "q=Tauber&endpoint=1", "q=Tauber&_external=1"):
        assert web.get("/en/search?" + query).status_code == 200, query[:40]
    for text in ("%25%25%25", "%5C%5C%5C"):
        html = web.get("/en/search?q=" + text).get_data(as_text=True)
        assert "No results" in html


def test_identified_persons_first_then_by_credits(catalogue_db):
    # Persons with life dates or an authority ID are the unambiguous ones: they lead,
    # then everyone by number of credits, whatever the name similarity.
    plain = add_person(catalogue_db, "Hugo")
    frey = add_person(catalogue_db, "Hugo Frey")
    wolf = add_person(catalogue_db, "Wolf, Hugo", birth_text="1860-03-13", death_text="1903-02-22")
    hoske = add_person(catalogue_db, "Hoske, Hugo", gnd="000000001")
    credits = {plain: 5, frey: 3, wolf: 1, hoske: 2}
    for pid, n in credits.items():
        for i in range(n):
            add_statement(catalogue_db, external_id=f"h{pid}-{i}", matrix_raw=f"Be {pid}{i}",
                          recording_key=f"lindstrom|BE|{pid}0{i}|", credits=(("Hugo", None, pid),))
    hits = search(catalogue_db, parse_query("Hugo"), SearchFilters()).persons
    assert [h.id for h in hits] == [hoske, wolf, plain, frey]

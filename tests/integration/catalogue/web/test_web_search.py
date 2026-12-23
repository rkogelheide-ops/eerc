# Search: discs found by exact matrix and catalogue numbers, fuzzy matches, persons, filters, matrix shortcut.

from catalogue.matrix import normalize_matrix
from catalogue.web.model import SearchFilters
from catalogue.web.queries.search import search
from catalogue.web.search_input import parse_query
from tests.catalogue_web_data import (
    add_person, add_statement, closed_source, disc_of, load_fixtures, person_id,
)

ODEON_KEY = normalize_matrix("Odeon", "xxB 8238").key


def _search(conn, text, **filters):
    return search(conn, parse_query(text), SearchFilters(**filters))


def _disc_ids(results):
    return [row.disc_id for row in results.discs.items]


def _disc(conn, external_id, source="dnb"):
    return disc_of(conn, source, external_id)


def test_exact_matrix_one_recording_redirects_to_recording(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="m1", matrix_raw="xxB 8238", recording_key=ODEON_KEY)
    assert _search(catalogue_db, "Odeon xxB 8238").redirect == ("recording", rid)
    assert _search(catalogue_db, "xxB 8238").redirect == ("recording", rid)
    response = web.get("/en/search?q=Odeon+xxB+8238")
    assert response.status_code == 302 and response.headers["Location"].endswith(f"/en/recording/{rid}")


def test_filter_prevents_redirect(web, catalogue_db):
    add_statement(catalogue_db, external_id="m1", matrix_raw="xxB 8238", recording_key=ODEON_KEY)
    family = normalize_matrix("Odeon", "xxB 8238").family
    results = _search(catalogue_db, "Odeon xxB 8238", family=family)
    assert results.redirect is None and _disc_ids(results) == [_disc(catalogue_db, "m1")]
    assert web.get(f"/en/search?q=Odeon+xxB+8238&label={family}").status_code == 200


def test_old_confirmed_parameter_is_ignored(web, catalogue_db):   # Review Focus 5
    add_statement(catalogue_db, external_id="m1", title="Lied", link_status="candidate")
    add_statement(catalogue_db, external_id="m2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|", title="Lied")
    html = web.get("/en/search?q=Lied&confirmed=1").get_data(as_text=True)
    assert f"/en/disc/{_disc(catalogue_db, 'm1')}" in html


def test_exact_catalogue_one_disc_redirects_to_disc(web, catalogue_db):
    add_statement(catalogue_db, external_id="c1", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  catalog_no="O-2181")
    add_statement(catalogue_db, external_id="c1", matrix_raw="Be 3", recording_key="lindstrom|BE|3|",
                  catalog_no="O-2181")
    disc = _disc(catalogue_db, "c1")
    assert _search(catalogue_db, "Odeon O-2181").redirect == ("disc", disc)
    response = web.get("/en/search?q=Odeon+O-2181")
    assert response.status_code == 302 and response.headers["Location"].endswith(f"/en/disc/{disc}")


def test_exact_catalogue_several_discs_lists(web, catalogue_db):
    add_statement(catalogue_db, external_id="c1", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  catalog_no="O-2181")
    add_statement(catalogue_db, source="bnf", external_id="c2", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  catalog_no="O 2181")
    results = _search(catalogue_db, "Odeon O-2181")
    assert results.redirect is None
    assert sorted(_disc_ids(results)) == sorted([_disc(catalogue_db, "c1"), _disc(catalogue_db, "c2", "bnf")])
    assert results.discs.total == 2


def test_catalogue_rule_wins_over_matrix(catalogue_db):   # Review Focus 4
    add_statement(catalogue_db, external_id="cat", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  catalog_no="xxB 8238")
    add_statement(catalogue_db, external_id="mx", matrix_raw="xxB 8238", recording_key=ODEON_KEY)
    assert _search(catalogue_db, "Odeon xxB 8238").redirect == ("disc", _disc(catalogue_db, "cat"))


def test_exact_matches_rank_before_fuzzy(catalogue_db):
    add_statement(catalogue_db, external_id="f", matrix_raw="xxB 82381", recording_key="lindstrom|B|82381|",
                  year_from=1900)
    add_statement(catalogue_db, external_id="e", matrix_raw="xxB 8238", recording_key=ODEON_KEY, year_from=1930)
    ids = _disc_ids(_search(catalogue_db, "Odeon xxB 8238", year_from=1800))   # filter: no redirect
    assert ids.index(_disc(catalogue_db, "e")) < ids.index(_disc(catalogue_db, "f"))


def test_hits_are_discs(web, catalogue_db):
    add_statement(catalogue_db, external_id="u1", recording_key=None, title="Lose Blätter")
    add_statement(catalogue_db, external_id="u2", title="Lose Blätter")
    results = _search(catalogue_db, "Lose Blätter")
    assert sorted(_disc_ids(results)) == sorted([_disc(catalogue_db, "u1"), _disc(catalogue_db, "u2")])
    html = web.get("/en/search?q=Lose+Bl%C3%A4tter").get_data(as_text=True)
    assert "Records (2)" in html and "Single entries" not in html and "/entry/" not in html
    assert f'href="/en/disc/{_disc(catalogue_db, "u1")}"' in html
    assert "Tonträger (2)" in web.get("/de/search?q=Lose+Bl%C3%A4tter").get_data(as_text=True)


def test_one_disc_per_record_even_with_two_matching_sides(catalogue_db):
    add_statement(catalogue_db, external_id="two", matrix_raw="Be 1", recording_key="lindstrom|BE|1|", title="Lied A")
    add_statement(catalogue_db, external_id="two", matrix_raw="Be 2", recording_key="lindstrom|BE|2|", title="Lied B")
    results = _search(catalogue_db, "Lied")
    assert _disc_ids(results) == [_disc(catalogue_db, "two")]
    assert results.discs.items[0].matrices == (("Be 1", False), ("Be 2", False))


def test_title_words(catalogue_db):
    add_statement(catalogue_db, external_id="t1", title="Vier Worte")
    assert _disc_ids(_search(catalogue_db, "vier worte")) == [_disc(catalogue_db, "t1")]


def test_title_without_accents(catalogue_db):
    add_statement(catalogue_db, external_id="t1", title="Das Mädchen")
    assert _disc_ids(_search(catalogue_db, "Madchen")) == [_disc(catalogue_db, "t1")]


def test_name_as_credited(catalogue_db):
    add_statement(catalogue_db, external_id="n1", title="X", credits=(("Sung by Leo Slezak", None, None),))
    results = _search(catalogue_db, "Slezak")
    assert _disc_ids(results) == [_disc(catalogue_db, "n1")]
    assert results.discs.items[0].performers == ("Sung by Leo Slezak",)


def test_discogs_row_shows_release_title(catalogue_db):
    load_fixtures(catalogue_db)
    rows = _search(catalogue_db, "Flamingo").discs.items
    row = next(r for r in rows if r.disc_id == _disc(catalogue_db, "372679", "discogs"))
    assert row.title == "Flamingo / Sleep"


def test_person_tauber(web, catalogue_db):
    load_fixtures(catalogue_db)
    pid = person_id(catalogue_db, gnd="118620967")
    results = _search(catalogue_db, "Tauber")
    hit = next(p for p in results.persons if p.id == pid)
    assert hit.name == "Tauber, Richard" and hit.name_source == "library" and hit.n_credits > 0
    html = web.get("/en/search?q=Tauber").get_data(as_text=True)
    assert f'/en/person/{pid}">Richard Tauber</a>' in html   # a DNB credit name, shown in direct order (#192)
    catalogue_db.execute("update person set name_source = 'gnd' where id = %s", (pid,))
    catalogue_db.commit()
    html = web.get("/en/search?q=Tauber").get_data(as_text=True)
    assert f'/en/person/{pid}">Richard Tauber</a>' in html


def _bachs(conn) -> int:
    """Three short names more similar to "bach" than the long one, which has the most credits."""
    for i, name in enumerate(("Bachs", "Bach-Lan", "Bacho")):
        pid = add_person(conn, name)
        add_statement(conn, external_id=f"b{i}", matrix_raw=f"Be 5{i}", recording_key=f"lindstrom|BE|5{i}|",
                      credits=((name, None, pid),))
    js = add_person(conn, "Bach, Johann Sebastian")
    for i in range(3):
        add_statement(conn, external_id=f"js{i}", matrix_raw=f"Be 6{i}", recording_key=f"lindstrom|BE|6{i}|",
                      credits=(("Bach", None, js),))
    return js


def test_long_name_with_many_credits_is_a_candidate(catalogue_db, monkeypatch):
    # #204: similarity favours short names; a whole-word match with many credits must not
    # be lost in the candidate step, with live counts and with the stored figures.
    from catalogue.web.queries import search as search_module
    monkeypatch.setattr(search_module, "PERSON_CANDIDATES", 2)
    js = _bachs(catalogue_db)
    assert [h.id for h in _search(catalogue_db, "bach").persons][:1] == [js]
    refresh_figures(catalogue_db)
    assert [h.id for h in _search(catalogue_db, "bach").persons][:1] == [js]


def test_person_without_public_credits_is_hidden(catalogue_db):
    closed = closed_source(catalogue_db)
    pid = add_person(catalogue_db, "Hidden, Person")
    add_statement(catalogue_db, source=closed, external_id="h", credits=(("Hidden", None, pid),))
    assert _search(catalogue_db, "Hidden").persons == ()


def test_wildcards_match_literally(catalogue_db):
    add_statement(catalogue_db, external_id="w1", title="Vier Worte", catalog_no="O 1",
                  credits=(("Tauber", None, None),))
    add_person(catalogue_db, "Tauber, Richard")
    for text in ("%", "_", "\\", "%%", "a%", "1_", "%%%", "\\\\\\", "...", "a b"):
        assert _search(catalogue_db, text).discs.total == 0, text


def test_search_hides_unpublished(catalogue_db):
    closed = closed_source(catalogue_db)
    add_statement(catalogue_db, source=closed, external_id="x1", matrix_raw="xxB 8238", recording_key=ODEON_KEY,
                  title="Geheim")
    add_statement(catalogue_db, external_id="x2", matrix_raw="Be 9", recording_key="lindstrom|BE|9|",
                  title="Geheim", withdrawn=True)
    for text in ("Odeon xxB 8238", "Geheim"):
        results = _search(catalogue_db, text)
        assert results.redirect is None and results.discs.total == 0


def test_records_without_disc_are_left_out(catalogue_db):
    add_statement(catalogue_db, external_id="old", title="Lied")
    catalogue_db.execute("update source_record set disc_id = null")
    catalogue_db.commit()
    assert _search(catalogue_db, "Lied").discs.total == 0


def test_listen_filter(web, catalogue_db):
    add_statement(catalogue_db, external_id="l1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  title="Lied", copy={"institution": "SLUB", "listen_url": "https://example.org/a"})
    add_statement(catalogue_db, external_id="l2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  title="Lied", copy={"institution": "SLUB", "listen_url": "https://example.org/b",
                                      "access_note": "reading room only"})
    add_statement(catalogue_db, external_id="l3", matrix_raw="Be 3", recording_key="lindstrom|BE|3|", title="Lied")
    assert len(_disc_ids(_search(catalogue_db, "Lied"))) == 3
    assert _disc_ids(_search(catalogue_db, "Lied", listenable=True)) == [_disc(catalogue_db, "l1")]
    html = web.get("/en/search?q=Lied&listen=1").get_data(as_text=True)
    assert f"/en/disc/{_disc(catalogue_db, 'l1')}" in html and "example.org/b" not in html


def test_period_filter(web, catalogue_db):
    add_statement(catalogue_db, external_id="p1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  title="Lied", year_from=1906, year_to=1908)
    add_statement(catalogue_db, external_id="p2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  title="Lied", year_from=1928)
    add_statement(catalogue_db, external_id="p3", matrix_raw="Be 3", recording_key="lindstrom|BE|3|", title="Lied")
    early, late = _disc(catalogue_db, "p1"), _disc(catalogue_db, "p2")
    assert _disc_ids(_search(catalogue_db, "Lied", year_from=1907, year_to=1910)) == [early]
    assert _disc_ids(_search(catalogue_db, "Lied", year_from=1920)) == [late]
    assert _disc_ids(_search(catalogue_db, "Lied", year_to=1906)) == [early]
    html = web.get("/en/search?q=Lied&from=1920&to=1930").get_data(as_text=True)
    assert f"/en/disc/{late}" in html and f"/en/disc/{early}" not in html


def test_filters_apply_per_disc(catalogue_db):
    # Year range over all of a disc's mentions; listenable if any copy is.
    add_statement(catalogue_db, external_id="d", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  title="Lied", year_from=1905)
    add_statement(catalogue_db, external_id="d", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  title="Anderes", year_from=1930, copy={"institution": "SLUB", "listen_url": "https://example.org/a"})
    disc = _disc(catalogue_db, "d")
    assert _disc_ids(_search(catalogue_db, "Lied", year_from=1925)) == [disc]
    assert _disc_ids(_search(catalogue_db, "Lied", listenable=True)) == [disc]


def test_row_years_leave_out_wide_ranges(web, catalogue_db):
    # A range wider than three calendar years ("19xx", "[193.]") gives no year (#221): the row shows
    # the other statements' years, else none.
    add_statement(catalogue_db, external_id="c1", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  title="Lied", date_text="19xx", year_from=1900, year_to=1999)
    add_statement(catalogue_db, external_id="c1", matrix_raw="Be 4", recording_key="lindstrom|BE|4|",
                  title="Lied", date_text="[192.]", year_from=1920, year_to=1929)
    add_statement(catalogue_db, external_id="c1", matrix_raw="Be 3", recording_key="lindstrom|BE|3|",
                  title="Lied", date_text="1936-1938", year_from=1936, year_to=1938)
    add_statement(catalogue_db, external_id="c2", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  title="Lied", date_text="[19xx]", year_from=1900, year_to=1999)
    rows = {row.disc_id: row for row in _search(catalogue_db, "Lied").discs.items}
    dated, undated = rows[_disc(catalogue_db, "c1")], rows[_disc(catalogue_db, "c2")]
    assert (dated.year_from, dated.year_to) == (1936, 1938)
    assert (undated.year_from, undated.year_to) == (None, None)
    assert _disc_ids(_search(catalogue_db, "Lied")) == [dated.disc_id, undated.disc_id]   # undated last
    assert _disc_ids(_search(catalogue_db, "Lied", year_from=1935, year_to=1936)) == [dated.disc_id]
    assert _disc_ids(_search(catalogue_db, "Lied", year_from=1910, year_to=1925)) == []
    html = web.get("/en/search?q=Lied").get_data(as_text=True)
    assert "1936–1938" in html and "1920s" not in html and "1900" not in html and "19xx" not in html


def test_label_filter(catalogue_db):
    add_statement(catalogue_db, external_id="f1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|", title="Lied")
    add_statement(catalogue_db, external_id="f2", matrix_raw="2181h", label="G&T",
                  recording_key="gramophone||2181|h", title="Lied", link_status="candidate")
    add_statement(catalogue_db, external_id="f3", recording_key=None, label="Gramophone", title="Lied")
    results = _search(catalogue_db, "Lied", family="gramophone")
    assert sorted(_disc_ids(results)) == sorted([_disc(catalogue_db, "f2"), _disc(catalogue_db, "f3")])
    assert len(_disc_ids(_search(catalogue_db, "Lied"))) == 3


def test_row_carries_the_matrix_reading(catalogue_db):   # Review Focus 3 of the frontend plan
    add_statement(catalogue_db, external_id="s1", title="Lied", matrix_uncertain=True)
    (row,) = _search(catalogue_db, "Lied").discs.items
    assert row.matrices == (("Be 7123", True),)
    add_statement(catalogue_db, external_id="s2", recording_key=None, matrix_raw="", title="Lied ohne")
    row = next(r for r in _search(catalogue_db, "Lied").discs.items if r.disc_id == _disc(catalogue_db, "s2"))
    assert row.matrices == ()


def test_pagination(web, catalogue_db):
    for i in range(55):
        add_statement(catalogue_db, external_id=f"g{i}", matrix_raw=f"Be {i + 1}",
                      recording_key=f"lindstrom|BE|{i + 1}|", title="Lied", year_from=1900 + i)
    p1 = search(catalogue_db, parse_query("Lied"), SearchFilters())
    p2 = search(catalogue_db, parse_query("Lied"), SearchFilters(), page=2)
    assert p1.discs.total == 55 and len(p1.discs.items) == 50 and len(p2.discs.items) == 5
    assert p1.discs.items[0].year_from == 1900
    assert 'href="/en/search?q=Lied&amp;page=2"' in web.get("/en/search?q=Lied").get_data(as_text=True)


def test_empty_text_gives_empty_results(catalogue_db):
    results = _search(catalogue_db, "  ")
    assert results.persons == () and results.discs.total == 0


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
    assert "Gezählt werden nur die ersten 2 Treffer" in web.get("/de/search?q=Lied").get_data(as_text=True)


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


def test_persons_with_every_word_in_the_name_lead(catalogue_db):
    # A name that contains each typed word as a whole word comes before
    # merely similar names, even well-known ones with many more credits.
    weissmann = add_person(catalogue_db, "Weissmann, Frieder", birth_text="1893-01-23", death_text="1984-01-04")
    carl = add_person(catalogue_db, "Friedemann, Carl", birth_text="1862-04-29")
    bach = add_person(catalogue_db, "Bach, Wilhelm Friedemann")
    credits = {weissmann: 4, carl: 2, bach: 1}
    for pid, n in credits.items():
        for i in range(n):
            add_statement(catalogue_db, external_id=f"f{pid}-{i}", matrix_raw=f"Be {pid}{i}",
                          recording_key=f"lindstrom|BE|{pid}0{i}|", credits=(("F", None, pid),))
    hits = search(catalogue_db, parse_query("friedemann"), SearchFilters()).persons
    assert [h.id for h in hits][:2] == [carl, bach]
    hits = search(catalogue_db, parse_query("Carl Friedemann"), SearchFilters()).persons
    assert [h.id for h in hits][0] == carl


def test_persons_found_without_accents(catalogue_db):
    # "Lehar" finds "Lehár, Franz" and "Lehár" finds "Lehar": accents are ignored both ways.
    franz = add_person(catalogue_db, "Lehár, Franz", birth_text="1870-04-30")
    plain = add_person(catalogue_db, "Lehar")
    for pid in (franz, plain):
        add_statement(catalogue_db, external_id=f"l{pid}", matrix_raw=f"Be {pid}",
                      recording_key=f"lindstrom|BE|{pid}|", credits=(("Lehár", None, pid),))
    for typed in ("Lehar", "Lehár", "lehar"):
        hits = search(catalogue_db, parse_query(typed), SearchFilters()).persons
        assert [h.id for h in hits][:2] == [franz, plain], typed


def test_row_list_header_title_as_on_the_record(web, catalogue_db):
    add_statement(catalogue_db, external_id="h1", title="Lose Blätter")
    assert "Title as on the record" in web.get("/en/search?q=Lose+Bl%C3%A4tter").get_data(as_text=True)
    assert "Titel wie auf dem Tonträger" in web.get("/de/search?q=Lose+Bl%C3%A4tter").get_data(as_text=True)


def test_search_form_names_catalogue_numbers(web, catalogue_db):
    html = web.get("/en/search").get_data(as_text=True)
    assert 'placeholder="Title, performer, matrix or cat. no."' in html


# --- Catalogue numbers by normalised keys (record_issue) ----------------------

def test_catalogue_key_finds_other_spelling(catalogue_db):
    add_statement(catalogue_db, external_id="hmv", label="His Master's Voice", catalog_no="E.G.1133")
    assert _search(catalogue_db, "HMV EG 1133").redirect == ("disc", _disc(catalogue_db, "hmv"))
    assert _search(catalogue_db, "E. G. 1133").redirect == ("disc", _disc(catalogue_db, "hmv"))


def test_catalogue_key_respects_the_label(catalogue_db):
    add_statement(catalogue_db, external_id="od", label="Odeon", catalog_no="O-2181")
    add_statement(catalogue_db, external_id="pa", label="Parlophon", catalog_no="O-2181")
    assert _search(catalogue_db, "Odeon O 2181").redirect == ("disc", _disc(catalogue_db, "od"))


def test_number_on_unknown_labels_lists(catalogue_db):   # Review Focus 5
    add_statement(catalogue_db, external_id="ty", label="Quorax", catalog_no="1099")
    add_statement(catalogue_db, external_id="do", label="Dounia", catalog_no="1099")
    for text in ("Quorax 1099", "1099"):
        assert _search(catalogue_db, text).redirect is None, text
    assert sorted(_disc_ids(_search(catalogue_db, "1099"))) == sorted(
        [_disc(catalogue_db, "ty"), _disc(catalogue_db, "do")])


def test_placeholder_label_is_never_the_jump_target(catalogue_db):
    add_statement(catalogue_db, external_id="zz", label="ZZ [Label unbekannt] (LC 0758)", catalog_no="4711")
    results = _search(catalogue_db, "4711")
    assert results.redirect is None and _disc_ids(results) == [_disc(catalogue_db, "zz")]


def test_unknown_label_lists_its_disc_and_others_with_the_number(catalogue_db):   # review, Important 1
    add_statement(catalogue_db, external_id="ty", label="Quorax", catalog_no="1099")
    add_statement(catalogue_db, external_id="do", label="Dounia", catalog_no="1099")
    results = _search(catalogue_db, "Quorax 1099")
    assert results.redirect is None
    assert sorted(_disc_ids(results)) == sorted([_disc(catalogue_db, "ty"), _disc(catalogue_db, "do")])


def test_unknown_label_alone_with_the_number_jumps(catalogue_db):
    add_statement(catalogue_db, external_id="ty", label="Quorax", catalog_no="1099")
    assert _search(catalogue_db, "Quorax 1099").redirect == ("disc", _disc(catalogue_db, "ty"))


def test_word_before_a_number_never_jumps_to_another_label(catalogue_db):
    add_statement(catalogue_db, external_id="do", label="Dounia", catalog_no="1099")
    results = _search(catalogue_db, "Caruso 1099")
    assert results.redirect is None and _disc_ids(results) == [_disc(catalogue_db, "do")]


def test_registry_label_keeps_unknown_spellings_of_its_family(catalogue_db):   # review, Important 2
    add_statement(catalogue_db, external_id="p1", label="Pathé", catalog_no="1234")
    add_statement(catalogue_db, source="bnf", external_id="p2", label="Pathé Frères", catalog_no="1234")
    add_statement(catalogue_db, source="bnf", external_id="o1", label="Odeon", catalog_no="1234")
    results = _search(catalogue_db, "Pathé 1234")
    assert results.redirect is None
    found = _disc_ids(results)
    assert _disc(catalogue_db, "p1") in found and _disc(catalogue_db, "p2", "bnf") in found


def test_search_row_uses_joined_title(catalogue_db):
    add_statement(catalogue_db, external_id="j1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|", title="Romanze, I. Teil")
    add_statement(catalogue_db, external_id="j2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|", title="Romanze, II. Teil")
    disc = _disc(catalogue_db, "j1")
    catalogue_db.execute("update source_record set disc_id = %s where external_id = 'j2'", (disc,))
    catalogue_db.commit()
    (row,) = _search(catalogue_db, "Romanze").discs.items
    assert row.title == "Romanze, I. Teil · Romanze, II. Teil"


# Search by work: the works block and the work-title branch of the record list.

from catalogue.web.queries.works import search_works  # noqa: E402
from tests.catalogue_web_data import add_work, link_work  # noqa: E402


def _side(conn, ext, n, title):
    return add_statement(conn, external_id=ext, matrix_raw=f"Be {n}", recording_key=f"lindstrom|BE|{n}|",
                         title=title)[1]


def test_translation_title_found_via_work(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Gianni Schicchi. O mio babbino caro", titles=(("O mio babbino caro", "variant"),))
    link_work(conn, _side(conn, "a", 1, "O du mein lieber Vater"), w, title_kind="translation")
    assert _disc_ids(_search(conn, "babbino")) == [_disc(conn, "a")]


def test_work_hits_rank_after_title_hits(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "O mio babbino caro")
    link_work(conn, _side(conn, "b", 2, "O du mein lieber Vater"), w)
    _side(conn, "a", 1, "Babbino")
    assert _disc_ids(_search(conn, "babbino")) == [_disc(conn, "a"), _disc(conn, "b")]


def test_works_block_names_the_parent_of_a_part(web, catalogue_db):
    # #126: a part and its parent with the same title are told apart in the works block.
    from tests.catalogue_web_data import add_part
    conn = catalogue_db
    stage = add_work(conn, "Berliner Luft", gnd="1")
    song = add_work(conn, "Berliner Luft", gnd="2")
    add_part(conn, song, stage)
    link_work(conn, _side(conn, "a", 1, "x"), stage)
    link_work(conn, _side(conn, "b", 2, "y"), song)
    hits = {h.id: h for h in search_works(conn, parse_query("berliner luft"))}
    assert (hits[song].parent_id, hits[song].parent_title) == (stage, "Berliner Luft")
    assert hits[stage].parent_id is None
    html = web.get("/en/search?q=berliner+luft").get_data(as_text=True)
    assert f'from <a href="/en/work/{stage}">Berliner Luft</a>' in html


def test_works_block_fuzzy_gnd_first(catalogue_db):
    conn = catalogue_db
    local = add_work(conn, "Habanera", origin="local")
    gnd = add_work(conn, "Habanera", gnd="1")
    add_work(conn, "Habanera", gnd="2")                    # no public link: not listed
    link_work(conn, _side(conn, "a", 1, "x"), local)
    link_work(conn, _side(conn, "b", 2, "y"), gnd)
    hits = search_works(conn, parse_query("habaner"))
    assert [(h.id, h.origin, h.discs) for h in hits] == [(gnd, "gnd", 1), (local, "local", 1)]


def test_works_block_whole_word_first(catalogue_db):
    conn = catalogue_db
    partial = add_work(conn, "Liebesträume", gnd="1")
    whole = add_work(conn, "Liebe", origin="local")
    for i, w in enumerate((partial, partial, whole)):
        link_work(conn, _side(conn, f"s{i}", i + 1, "x"), w)
    assert [h.id for h in search_works(conn, parse_query("liebe"))][0] == whole


def test_partial_word_does_not_hit_branch(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    link_work(conn, _side(conn, "a", 1, "L'amour est un oiseau rebelle"), w)
    results = _search(conn, "habaner")
    assert [h.id for h in results.works] == [w] and _disc_ids(results) == []


def test_punctuation_only_input_has_no_works(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    link_work(conn, _side(conn, "a", 1, "x"), w)
    assert _search(conn, "--").works == () and search_works(conn, parse_query("a")) == ()


def test_rejected_and_closed_links_not_found(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    link_work(conn, _side(conn, "a", 1, "x"), w, status="rejected")
    link_work(conn, add_statement(conn, source=closed_source(conn), external_id="b", title="y")[1], w)
    results = _search(conn, "habanera")
    assert results.works == () and _disc_ids(results) == []


def test_search_page_shows_works_block(web, catalogue_db):
    w = add_work(catalogue_db, "Habanera", composer_text="Bizet, Georges")
    link_work(catalogue_db, _side(catalogue_db, "a", 1, "x"), w)
    html = web.get("/en/search?q=habanera").get_data(as_text=True)
    assert 'id="h-works"' in html and f'href="/en/work/{w}"' in html and "Bizet" in html


def test_works_block_finds_typo_by_similarity(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    link_work(conn, _side(conn, "a", 1, "x"), w)
    assert [h.id for h in search_works(conn, parse_query("habanara"))] == [w]


def test_works_block_substring_hits_skip_similarity(catalogue_db, monkeypatch):
    # Enough substring candidates: the (slow, unselective) similarity search is not run.
    from catalogue.web.queries import works
    conn = catalogue_db
    monkeypatch.setattr(works, "WORK_CANDIDATES", 2)
    for i in range(2):
        w = add_work(conn, f"Liebeslied {i}")
        link_work(conn, _side(conn, f"s{i}", i + 1, "x"), w)
    real = conn.execute
    seen = []
    monkeypatch.setattr(conn, "execute", lambda sql, *a, **k: (seen.append(str(sql)), real(sql, *a, **k))[1])
    assert len(search_works(conn, parse_query("liebe"))) == 2
    assert not any(" % " in sql or "%%" in sql for sql in seen)


def test_works_block_similarity_only_without_substring_hits(catalogue_db):
    # Similar titles are a typo fallback: with any title containing the input they stay out
    # (owner, #98: on the full data they were mostly noise, e.g. "La paloma" for "Tauber").
    conn = catalogue_db
    exact = add_work(conn, "Habanera")
    similar = add_work(conn, "Habanero")
    link_work(conn, _side(conn, "a", 1, "x"), exact)
    link_work(conn, _side(conn, "b", 2, "y"), similar)
    assert [h.id for h in search_works(conn, parse_query("habanera"))] == [exact]


def test_leading_article_matches_stored_titles(catalogue_db):
    # Stored titles drop a leading article (catalogue.works.text.normalize); so must the input.
    conn = catalogue_db
    w = add_work(conn, "La traviata")
    link_work(conn, _side(conn, "a", 1, "Libiamo ne' lieti calici"), w)
    results = _search(conn, "La traviata")
    assert _disc_ids(results) == [_disc(conn, "a")] and [h.id for h in results.works] == [w]


def test_short_words_only_skip_work_search(catalogue_db):
    # No word of three letters: no trigram to use, so neither the branch nor the works block runs.
    from catalogue.web.queries.works import work_hit_condition
    conn = catalogue_db
    w = add_work(conn, "Op 9")
    link_work(conn, _side(conn, "a", 1, "x"), w)
    assert work_hit_condition(parse_query("Op 9")) is None
    assert search_works(conn, parse_query("la du")) == ()


def test_name_branch_finds_credits_of_a_common_word(catalogue_db):
    # The name branch is rewritten so the planner uses the trigram index (#98); it must
    # still find every credit that contains the typed text.
    add_statement(catalogue_db, external_id="l1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  title="A", credits=(("Liebermann, Max", None, None),))
    add_statement(catalogue_db, external_id="l2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  title="B", credits=(("Lieber, Hans", None, None),))
    add_statement(catalogue_db, external_id="l3", matrix_raw="Be 3", recording_key="lindstrom|BE|3|",
                  title="C", credits=(("Müller", None, None),))
    found = _disc_ids(_search(catalogue_db, "lieb"))
    assert _disc(catalogue_db, "l1") in found and _disc(catalogue_db, "l2") in found
    assert _disc(catalogue_db, "l3") not in found


def test_name_branch_over_the_cap_keeps_the_lowest_mentions(catalogue_db, monkeypatch):
    # Over MAX_HITS the branch keeps the matching mentions with the lowest ids, the same
    # ones on every request (stable pages; the set the search showed before #98).
    from catalogue.web.queries import search as search_module
    monkeypatch.setattr(search_module, "MAX_HITS", 2)
    for i in range(1, 4):
        add_statement(catalogue_db, external_id=f"k{i}", matrix_raw=f"Be {i}", recording_key=f"lindstrom|BE|{i}|",
                      title="X", credits=((f"Kalinka {i}", None, None),))
    # Move the first mention and its credit to the end of their tables, so a scan in physical
    # order sees them last.
    catalogue_db.execute("update mention_person set name_as_credited = name_as_credited || ''"
                         " where name_as_credited = 'Kalinka 1'")
    catalogue_db.execute("update mention set title = title || '' where id = (select min(id) from mention)")
    catalogue_db.commit()
    assert set(_disc_ids(_search(catalogue_db, "kalinka"))) == {_disc(catalogue_db, "k1"), _disc(catalogue_db, "k2")}


# The persons and works blocks read their counts from the search figures once the pipeline
# has stored them (#98), and count live only before that.

from catalogue.figures import refresh_figures  # noqa: E402


def _hugos_and_works(conn) -> None:
    for pid, n in {add_person(conn, "Hugo"): 3, add_person(conn, "Hugo Frey"): 2,
                   add_person(conn, "Wolf, Hugo", birth_text="1860-03-13"): 1}.items():
        for i in range(n):
            add_statement(conn, external_id=f"h{pid}-{i}", matrix_raw=f"Be {pid}{i}",
                          recording_key=f"lindstrom|BE|{pid}0{i}|", credits=(("Hugo", None, pid),))
    partial = add_work(conn, "Hugos Liebesträume", gnd="1")
    whole = add_work(conn, "Hugo", origin="local")
    for i, w in enumerate((partial, partial, whole)):
        link_work(conn, _side(conn, f"w{i}", 900 + i, "x"), w)


def test_persons_and_works_same_from_snapshot(catalogue_db):
    conn = catalogue_db
    load_fixtures(conn)
    _hugos_and_works(conn)
    queries = ("Hugo", "Tauber", "liebe")
    live = [(_search(conn, q).persons, _search(conn, q).works) for q in queries]
    refresh_figures(conn)
    assert [(_search(conn, q).persons, _search(conn, q).works) for q in queries] == live
    assert any(persons for persons, _works in live) and any(works for _persons, works in live)


def test_new_person_waits_for_the_next_refresh(catalogue_db):   # Review Focus 5
    conn = catalogue_db
    _hugos_and_works(conn)
    refresh_figures(conn)
    late = add_person(conn, "Hugo Late")
    add_statement(conn, external_id="late", matrix_raw="Be 999", recording_key="lindstrom|BE|999|",
                  credits=(("Hugo", None, late),))
    assert late not in [h.id for h in _search(conn, "Hugo").persons]
    refresh_figures(conn)
    assert late in [h.id for h in _search(conn, "Hugo").persons]


def test_snapshot_rows_of_withdrawn_credits_vanish_after_refresh(catalogue_db):
    conn = catalogue_db
    _hugos_and_works(conn)
    refresh_figures(conn)
    wolf = person_id(conn, name="Wolf, Hugo")
    conn.execute("update source_record set withdrawn_at = now() where external_id = %s", (f"h{wolf}-0",))
    conn.commit()
    refresh_figures(conn)
    assert wolf not in [h.id for h in _search(conn, "Hugo").persons]


# Placeholders (#162): no search figure, no search hit, with stored figures and when counted live.

def _placeholder_with_credit(conn) -> int:
    pid = add_person(conn, "unbekannter Urheber", wikidata="Q56678558", kind="placeholder")
    add_statement(conn, external_id="ph", matrix_raw="Be 777", recording_key="lindstrom|BE|777|",
                  credits=(("unbekannter Urheber", "Komponist", pid),))
    return pid


def test_placeholders_get_no_search_figure(catalogue_db):
    pid = _placeholder_with_credit(catalogue_db)
    refresh_figures(catalogue_db)
    assert catalogue_db.execute("select 1 from person_figures where person_id = %s", (pid,)).fetchone() is None


def test_placeholders_are_no_search_hit(catalogue_db):
    pid = _placeholder_with_credit(catalogue_db)
    assert pid not in [h.id for h in _search(catalogue_db, "unbekannter Urheber").persons]   # counted live
    refresh_figures(catalogue_db)
    assert pid not in [h.id for h in _search(catalogue_db, "unbekannter Urheber").persons]   # stored figures


def test_ensemble_search_hit_is_marked(web, catalogue_db):
    pid = add_person(catalogue_db, "Berliner Philharmoniker", kind="ensemble")
    add_statement(catalogue_db, external_id="e1", credits=(("Berliner Philharmoniker", "Orchester", pid, "ensemble"),))
    html = web.get("/en/search?q=Berliner+Philharmoniker").get_data(as_text=True)
    hits = html.split('class="person-hits"', 1)[1].split("</ul>", 1)[0]
    assert f"/person/{pid}" in hits and '<span class="who">Ensemble</span>' in hits


def test_disc_row_shows_derived_performer(catalogue_db):   # #129
    from rebuild.stage_b_facts import run_recording_facts

    p = add_person(catalogue_db, "Enrico Caruso")
    add_statement(catalogue_db, source="discogs", external_id="rel", credits=(("E. Caruso", "Vocals", p, "vocal"),))
    add_statement(catalogue_db, source="dnb", external_id="idn", catalog_no="DNB 1")
    run_recording_facts(catalogue_db)
    catalogue_db.commit()
    rows = {row.disc_id: row for row in _search(catalogue_db, "Be 7123").discs.items}
    dnb = rows[disc_of(catalogue_db, "dnb", "idn")]
    assert dnb.performers == () and dnb.derived_performers == ("Enrico Caruso",)


def test_disc_row_hides_derived_performer_when_entry_names_one(catalogue_db):   # #129
    from rebuild.stage_b_facts import run_recording_facts

    p = add_person(catalogue_db, "Enrico Caruso")
    add_statement(catalogue_db, source="discogs", external_id="rel", credits=(("E. Caruso", "Vocals", p, "vocal"),))
    add_statement(catalogue_db, source="dnb", external_id="idn", catalog_no="DNB 1",
                  credits=(("Caruso", "Tenor", None, "vocal"),))
    run_recording_facts(catalogue_db)
    catalogue_db.commit()
    rows = {row.disc_id: row for row in _search(catalogue_db, "Be 7123").discs.items}
    dnb = rows[disc_of(catalogue_db, "dnb", "idn")]
    assert dnb.performers == ("Caruso",) and dnb.derived_performers == ()

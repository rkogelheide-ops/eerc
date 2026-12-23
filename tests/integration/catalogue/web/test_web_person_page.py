# Person page: rows, counts, pagination, publication filter, redirects.

import pytest

from catalogue.web.queries.persons import get_person
from tests.catalogue_web_data import add_person, add_statement, closed_source, disc_of, load_fixtures, person_id


def test_tauber_page_lists_fixture_recordings(web, catalogue_db):
    load_fixtures(catalogue_db)
    pid = person_id(catalogue_db, gnd="118620967")
    html = web.get(f"/de/person/{pid}").get_data(as_text=True)
    assert "Richard Tauber" in html and "https://d-nb.info/gnd/118620967" in html and 'class="mx"' in html


def test_person_page_hides_musicbrainz_and_discogs_links(web, catalogue_db):
    load_fixtures(catalogue_db)
    pid = person_id(catalogue_db, gnd="118620967")
    catalogue_db.execute("update person set musicbrainz = 'mb-1', discogs = '42' where id = %s", (pid,))
    catalogue_db.commit()
    html = web.get(f"/en/person/{pid}").get_data(as_text=True)
    assert "https://d-nb.info/gnd/118620967" in html
    assert "musicbrainz.org" not in html and "discogs.com/artist" not in html


def _sixty_recordings_and_one_entry(conn) -> int:
    pid = add_person(conn, "Test, Person")
    for i in range(60):
        add_statement(conn, external_id=f"p{i}", matrix_raw=f"Be {i + 1}",
                      recording_key=f"lindstrom|BE|{i + 1}|", year_from=1900 + i % 30,
                      credits=(("Test", "Tenor", pid),))
    add_statement(conn, external_id="u", recording_key=None, link_status=None, link_method=None,
                  credits=(("Test", None, pid),))
    return pid


def test_person_page_pagination_counts_discs(catalogue_db):
    pid = _sixty_recordings_and_one_entry(catalogue_db)
    p1 = get_person(catalogue_db, pid)
    p2 = get_person(catalogue_db, pid, page=2)
    assert p1.rows.total == 61 and len(p1.rows.items) == 50 and len(p2.rows.items) == 11
    assert p1.counts == {"discs": 61}
    assert p1.rows.items[0].year_from == 1900
    assert p2.rows.items[-1].disc_id == disc_of(catalogue_db, "dnb", "u")    # no year: last


def test_century_only_dates_sort_as_undated(catalogue_db):
    pid = add_person(catalogue_db, "Test, Person")
    add_statement(catalogue_db, external_id="c", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  date_text="19xx", year_from=1900, year_to=1999, credits=(("Test", "Tenor", pid),))
    add_statement(catalogue_db, external_id="d", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  year_from=1930, credits=(("Test", "Tenor", pid),))
    items = get_person(catalogue_db, pid).rows.items
    assert [r.disc_id for r in items] == [disc_of(catalogue_db, "dnb", "d"), disc_of(catalogue_db, "dnb", "c")]
    assert items[1].year_from is None


def test_rows_are_ordered_by_year_then_matrix(catalogue_db):
    pid = _sixty_recordings_and_one_entry(catalogue_db)
    items = get_person(catalogue_db, pid, per_page=100).rows.items
    dated = [r for r in items if r.year_from is not None]
    assert [r.year_from for r in dated] == sorted(r.year_from for r in dated)
    # Same year 1900: Be 1 and Be 31, matrix order.
    assert [r.matrices[0][0] for r in dated[:2]] == ["Be 1", "Be 31"]


def test_person_rows_are_discs(web, catalogue_db):
    pid = add_person(catalogue_db, "Singer, A", name_source="gnd")
    add_statement(catalogue_db, external_id="linked", credits=(("A", "Tenor", pid),))
    add_statement(catalogue_db, source="bnf", external_id="loose", recording_key=None, matrix_raw="",
                  credits=(("A", "Tenor", pid),))
    page = get_person(catalogue_db, pid)
    assert sorted(r.disc_id for r in page.rows.items) == sorted(
        [disc_of(catalogue_db, "dnb", "linked"), disc_of(catalogue_db, "bnf", "loose")])
    html = web.get(f"/en/person/{pid}").get_data(as_text=True)
    assert "Records" in html and "/en/recording/" not in html
    assert f'href="/en/disc/{disc_of(catalogue_db, "bnf", "loose")}"' in html
    assert "Tonträger" in web.get(f"/de/person/{pid}").get_data(as_text=True)


def test_person_credited_on_both_sides_counts_one_disc(catalogue_db):
    pid = add_person(catalogue_db, "Singer, A")
    for raw, key in (("Be 1", "lindstrom|BE|1|"), ("Be 2", "lindstrom|BE|2|")):
        add_statement(catalogue_db, external_id="both", matrix_raw=raw, recording_key=key,
                      credits=(("A", "Tenor", pid),))
    page = get_person(catalogue_db, pid)
    assert page.counts == {"discs": 1} and page.rows.total == 1
    assert page.rows.items[0].matrices == (("Be 1", False), ("Be 2", False))


def test_row_values_come_from_the_anchor(catalogue_db):
    pid = add_person(catalogue_db, "Singer, A", name_source="gnd")
    other = add_person(catalogue_db, "Player, B", name_source="gnd")
    add_statement(catalogue_db, source="slub", external_id="s1", title="Holding title", catalog_no="O-1",
                  year_from=1910, link_status="candidate", link_method="matrix_uncertain", matrix_uncertain=True,
                  credits=(("Singer, A", "Interpret, Tenor", pid), ("Player, B", "Interpret, Klavier", other),
                           ("Komp, C", "Komponist", None)),
                  copy={"institution": "SLUB", "listen_url": "https://example.org/a"})
    add_statement(catalogue_db, source="slub", external_id="s1", matrix_raw="Be 7124",
                  recording_key="lindstrom|BE|7124|", title="Other side", year_from=1911,
                  credits=(("Player, B", "Interpret, Klavier", other),))
    page = get_person(catalogue_db, pid)
    (row,) = page.rows.items
    assert row.disc_id == disc_of(catalogue_db, "slub", "s1") and row.title == "Holding title"
    assert row.year_from == 1910 and row.catalog_no == "O-1" and row.listen_url == "https://example.org/a"
    assert row.performers == ("A Singer", "B Player")
    assert row.matrices == (("Be 7123", True), ("Be 7124", False)) and row.categories == ("vocal",)
    assert set(page.categories) == {"vocal"} and page.credited_as == ()  # the own name is no variant


def test_person_page_hides_unpublished(catalogue_db):
    pid = add_person(catalogue_db, "Test, Person")
    add_statement(catalogue_db, external_id="pub", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  credits=(("Test", None, pid),))
    add_statement(catalogue_db, source=closed_source(catalogue_db), external_id="x", matrix_raw="Be 2",
                  recording_key="lindstrom|BE|2|", credits=(("Hidden name", None, pid),))
    add_statement(catalogue_db, external_id="gone", matrix_raw="Be 3", recording_key="lindstrom|BE|3|",
                  withdrawn=True, credits=(("Gone name", None, pid),))
    add_statement(catalogue_db, source=closed_source(catalogue_db), external_id="y", recording_key=None,
                  credits=(("Hidden name", None, pid),))
    page = get_person(catalogue_db, pid)
    assert page.counts == {"discs": 1}
    assert [r.matrices for r in page.rows.items] == [(("Be 1", False),)] and page.credited_as == ()  # "Hidden name", "Gone name" not listed


def test_records_without_disc_are_left_out(catalogue_db):
    pid = add_person(catalogue_db, "Test, Person")
    add_statement(catalogue_db, external_id="new", credits=(("Test", None, pid),))
    add_statement(catalogue_db, external_id="old", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  credits=(("Test", None, pid),))
    catalogue_db.execute("update source_record set disc_id = null where external_id = 'old'")
    catalogue_db.commit()
    assert get_person(catalogue_db, pid).counts == {"discs": 1}


def test_unknown_person_is_none(catalogue_db):
    assert get_person(catalogue_db, 999999) is None


def test_person_page_shows_counts_and_coverage(web, catalogue_db):
    pid = _sixty_recordings_and_one_entry(catalogue_db)
    html = web.get(f"/de/person/{pid}").get_data(as_text=True)
    assert '<span class="count">61</span>' in html and "bestätigt" not in html
    assert "Beruht auf dem, was die Quellen verzeichnen" not in html
    assert 'rel="next"' in html and "confirmed=1" not in html
    html = web.get(f"/en/person/{pid}?page=2").get_data(as_text=True)
    assert '<span class="count">61</span>' in html and "incl. candidates" not in html
    assert "Based on what the sources record" not in html and "unconfirmed links" not in html
    assert "c-status" not in html
    assert 'rel="prev"' in html


@pytest.mark.parametrize("value", ["0", "-3", "abc", "999"])
def test_bad_page_parameter(web, catalogue_db, value):
    pid = _sixty_recordings_and_one_entry(catalogue_db)
    r = web.get(f"/en/person/{pid}?page={value}")
    assert r.status_code == 200


def test_merged_person_redirects(web, catalogue_db):
    pid = add_person(catalogue_db, "Test, Person")
    add_statement(catalogue_db, external_id="m1", credits=(("Test", "Tenor", pid),))
    catalogue_db.execute("insert into person_redirect (old_id, new_id) values (%s, %s)", (pid + 100, pid))
    catalogue_db.commit()
    r = web.get(f"/en/person/{pid + 100}?page=2")
    assert r.status_code == 301 and r.headers["Location"].endswith(f"/en/person/{pid}?page=2")
    # Arguments the pages do not know are dropped instead of reaching url_for.
    r = web.get(f"/en/person/{pid + 100}?confirmed=1&endpoint=1&lang=xx&_method=POST")
    assert r.status_code == 301 and r.headers["Location"].endswith(f"/en/person/{pid}")
    assert web.get(r.headers["Location"]).status_code == 200


def test_neutral_person_url_redirects_by_language(web, catalogue_db):
    pid = add_person(catalogue_db, "Test, Person")
    r = web.get(f"/person/{pid}", headers={"Accept-Language": "en"})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/en/person/{pid}")


def test_unknown_person_404(web, catalogue_db):
    assert web.get("/en/person/999999").status_code == 404


def test_person_known_only_from_closed_source_is_hidden(web, catalogue_db):
    pid = add_person(catalogue_db, "Hidden, Person", gnd="000000001")
    add_statement(catalogue_db, source=closed_source(catalogue_db), external_id="closed-only",
                  credits=(("Hidden", None, pid),))
    assert get_person(catalogue_db, pid) is None
    assert web.get(f"/en/person/{pid}").status_code == 404


def test_person_known_only_from_withdrawn_record_is_hidden(web, catalogue_db):
    pid = add_person(catalogue_db, "Gone, Person")
    add_statement(catalogue_db, external_id="withdrawn-only", withdrawn=True, credits=(("Gone", None, pid),))
    assert get_person(catalogue_db, pid) is None
    assert web.get(f"/en/person/{pid}").status_code == 404


def test_old_confirmed_parameter_is_ignored(web, catalogue_db):   # Review Focus 5
    pid = add_person(catalogue_db, "Test, Person")
    add_statement(catalogue_db, external_id="cand", link_status="candidate", link_method="matrix_uncertain",
                  credits=(("Test", None, pid),))
    html = web.get(f"/en/person/{pid}?confirmed=1").get_data(as_text=True)
    assert "/en/disc/" in html and "No published catalogue entry credits this person." not in html


def test_inverted_person_name_shown_in_direct_order(web, catalogue_db):
    pid = add_person(catalogue_db, "Cleva, Fausto", name_source="gnd")
    other = add_person(catalogue_db, "Vigoda, Samuel", name_source="gnd")
    add_statement(catalogue_db, external_id="c", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  credits=(("Fausto Cleva", "Dirigent", pid), ("Vigoda", "Violine", other)))
    html = web.get(f"/en/person/{pid}").get_data(as_text=True)
    assert "<h1>Fausto Cleva</h1>" in html and "<title>Fausto Cleva - " in html
    assert "Fausto Cleva; Samuel Vigoda" in html
    assert "Cleva, Fausto" not in html


def test_names_not_from_gnd_keep_their_comma(web, catalogue_db):
    pid = add_person(catalogue_db, "Joe Mares, Jr.")                                 # from a Discogs credit
    label = add_person(catalogue_db, "Johann Strauss, Vater", wikidata="Q1", name_source="wikidata")
    add_statement(catalogue_db, source="discogs", external_id="j", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  credits=(("Joe Mares, Jr.", "Clarinet", pid), ("Strauss", "Violin", label)))
    html = web.get(f"/en/person/{pid}").get_data(as_text=True)
    assert "<h1>Joe Mares, Jr.</h1>" in html and "<title>Joe Mares, Jr. - " in html
    assert "Joe Mares, Jr.; Johann Strauss, Vater" in html
    assert "Jr. Joe Mares" not in html and "Vater Johann Strauss" not in html


def test_person_page_starts_with_kicker_without_card(web, catalogue_db):
    pid = add_person(catalogue_db, "Tauber, Richard")
    add_statement(catalogue_db, external_id="pk", credits=(("Richard Tauber", "Interpret", pid),))
    html = web.get(f"/en/person/{pid}").get_data(as_text=True)
    head = html.split("<h1", 1)[0]
    assert 'class="kicker"' in head and 'class="card"' not in head and 'class="type-line"' not in head


def test_person_row_uses_joined_title(catalogue_db):
    pid = add_person(catalogue_db, "Singer, A")
    add_statement(catalogue_db, external_id="j1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  title="Romanze, I. Teil", credits=(("A", "Tenor", pid),))
    add_statement(catalogue_db, external_id="j2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  title="Romanze, II. Teil", credits=(("A", "Tenor", pid),))
    catalogue_db.execute("update source_record set disc_id = %s where external_id = 'j2'",
                         (disc_of(catalogue_db, "dnb", "j1"),))
    catalogue_db.commit()
    (row,) = get_person(catalogue_db, pid).rows.items
    assert row.title == "Romanze, I. Teil · Romanze, II. Teil"


# Works of a composer (catalogue.web.queries.works.person_works).

from catalogue.web.queries.works import person_works  # noqa: E402
from tests.catalogue_web_data import add_work, link_work  # noqa: E402


def _linked_side(conn, ext, n):
    return add_statement(conn, external_id=ext, matrix_raw=f"Be {n}", recording_key=f"lindstrom|BE|{n}|")[1]


def test_person_works_ordered_by_disc_count(catalogue_db):
    conn = catalogue_db
    pid = add_person(conn, "Puccini, Giacomo")
    tosca, boheme = add_work(conn, "Tosca", composer_person_id=pid), add_work(conn, "La bohème", composer_person_id=pid)
    link_work(conn, _linked_side(conn, "a", 1), tosca)
    link_work(conn, _linked_side(conn, "b", 2), tosca)
    link_work(conn, _linked_side(conn, "c", 3), boheme)
    assert [(w.title, w.discs) for w in person_works(conn, pid)] == [("Tosca", 2), ("La bohème", 1)]


def test_person_works_skip_unlinked_and_text_only_composers(catalogue_db):
    conn = catalogue_db
    pid = add_person(conn, "Puccini, Giacomo")
    add_work(conn, "Tosca", composer_person_id=pid)                          # no link
    text_only = add_work(conn, "Turandot", origin="local", composer_text="Puccini, Giacomo")
    link_work(conn, _linked_side(conn, "a", 1), text_only)
    rejected = add_work(conn, "Edgar", composer_person_id=pid)
    link_work(conn, _linked_side(conn, "b", 2), rejected, status="rejected")
    assert person_works(conn, pid) == ()


def test_person_works_name_the_parent_of_a_part(web, catalogue_db):
    # #126: Lincke's song "Berliner Luft" and the stage work of the same title.
    from tests.catalogue_web_data import add_part
    conn = catalogue_db
    pid = add_person(conn, "Lincke, Paul")
    stage = add_work(conn, "Berliner Luft", composer_person_id=pid, gnd="1")
    song = add_work(conn, "Berliner Luft", composer_person_id=pid, gnd="2")
    add_part(conn, song, stage)
    # A credit, so that the person page exists.
    _, credited = add_statement(conn, external_id="a", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                                credits=(("Lincke", "Komponist", pid),))
    link_work(conn, credited, stage)
    link_work(conn, _linked_side(conn, "b", 2), song)
    works = {w.id: w for w in person_works(conn, pid)}
    assert (works[song].parent_id, works[song].parent_title) == (stage, "Berliner Luft")
    assert works[stage].parent_id is None
    html = web.get(f"/en/person/{pid}").get_data(as_text=True)
    assert f'from <a href="/en/work/{stage}">Berliner Luft</a>' in html


def test_person_page_folds_works_after_20(web, catalogue_db):
    conn = catalogue_db
    pid = add_person(conn, "Puccini, Giacomo")
    _, mid = add_statement(conn, external_id="p", credits=(("Puccini", "Komponist", pid),))
    for i in range(21):
        link_work(conn, mid, add_work(conn, f"Work {i:02d}", composer_person_id=pid))
    html = web.get(f"/en/person/{pid}").get_data(as_text=True)
    section = html.split('id="h-works"')[1].split("</section>")[0]
    shown, folded = section.split("<details")
    assert shown.count('href="/en/work/') == 20 and folded.count('href="/en/work/') == 1


def test_composer_works_lookup_is_indexed(catalogue_db):
    # Every person page asks for the person's works; without the index that is a full scan of work.
    assert catalogue_db.execute(
        "select 1 from pg_indexes where tablename = 'work' and indexdef like '%%(composer_person_id)%%'").fetchone()


def test_person_page_links_sbn_authority(web, catalogue_db):
    load_fixtures(catalogue_db)
    pid = person_id(catalogue_db, gnd="118620967")
    catalogue_db.execute("update person set sbn = 'DDSV025927' where id = %s", (pid,))
    catalogue_db.commit()
    html = web.get(f"/en/person/{pid}").get_data(as_text=True)
    assert 'href="https://opac.sbn.it/nome/DDSV025927"' in html and ">SBN</a>" in html


def test_estimated_year_shown_and_sorted_with_own_years(catalogue_db):
    # Years estimated from catalogue-number neighbours (#227) sort between own years.
    from rebuild.stage_b_estimates import run_year_estimates
    from tests.catalogue_web_data import add_numbered_disc
    pid = add_person(catalogue_db, "Tauber, Richard")
    for i, n in enumerate((800, 810, 820)):
        add_numbered_disc(catalogue_db, f"n{i}", n, 1908, title="Other")
    mentions = [add_numbered_disc(catalogue_db, "late", 5000, 1911)[1], add_numbered_disc(catalogue_db, "t", 805)[1],
                add_numbered_disc(catalogue_db, "early", 9000, 1905)[1]]
    for mid in mentions:
        catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, role, person_id)"
                             " values (%s, 0, 'Tauber, Richard', 'Tenor', %s)", (mid, pid))
    run_year_estimates(catalogue_db)
    items = get_person(catalogue_db, pid).rows.items
    assert [(r.year_from, r.estimate.year if r.estimate else None) for r in items] == [
        (1905, None), (None, 1908), (1911, None)]


def test_derived_recording_year_shown_and_sorted(catalogue_db):
    # The recording year from another mention of the same recording (#129) sorts with own years.
    from rebuild.stage_b_years import run_recording_years
    pid = add_person(catalogue_db, "Tauber, Richard")
    credit = (("Tauber, Richard", "Tenor", pid),)
    add_statement(catalogue_db, source="dnb", external_id="late", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  year_from=1911, credits=credit)
    add_statement(catalogue_db, source="dnb", external_id="bare", credits=credit)
    add_statement(catalogue_db, source="discogs", external_id="dated", year_from=1907)   # same recording as "bare"
    run_recording_years(catalogue_db)
    items = get_person(catalogue_db, pid).rows.items
    assert [(r.year_from, r.year_source) for r in items] == [(1907, "Discogs"), (1911, None)]


def test_recording_year_of_the_other_side_is_not_shown(catalogue_db):
    from rebuild.stage_b_years import run_recording_years
    pid = add_person(catalogue_db, "Tauber, Richard")
    add_statement(catalogue_db, source="dnb", external_id="two", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  credits=(("Tauber, Richard", "Tenor", pid),))
    add_statement(catalogue_db, source="dnb", external_id="two", matrix_raw="Be 2", recording_key="lindstrom|BE|2|")
    add_statement(catalogue_db, source="discogs", external_id="other", matrix_raw="Be 2",
                  recording_key="lindstrom|BE|2|", year_from=1905)
    run_recording_years(catalogue_db)
    [row] = get_person(catalogue_db, pid).rows.items
    assert (row.year_from, row.year_source) == (None, None)


def test_placeholder_page_is_gone(web, catalogue_db):
    # A placeholder ("Unknown author") has no page of its own (#162).
    pid = add_person(catalogue_db, "Unknown author", wikidata="Q56678558", kind="placeholder")
    add_statement(catalogue_db, external_id="a", credits=(("Unbekannt", "Komponist", pid, "composer"),))
    assert web.get(f"/en/person/{pid}").status_code == 410


def test_placeholder_page_is_gone_without_the_page_query(web, catalogue_db, monkeypatch):
    # "unbekannter Urheber" was the largest page: its 410 must not run the page query first.
    from catalogue.web.queries import persons
    pid = add_person(catalogue_db, "unbekannter Urheber", wikidata="Q56678558", kind="placeholder")
    add_statement(catalogue_db, external_id="a", credits=(("Unbekannt", "Komponist", pid, "composer"),))
    monkeypatch.setattr(persons, "PERSON_PAGE_SQL", "select no_such_column")
    assert web.get(f"/en/person/{pid}").status_code == 410


# --- discs reached through another entry of the same recording (#129) ---

def _caruso_on_two_entries(conn):
    from rebuild.stage_b_facts import run_recording_facts

    p = add_person(conn, "Enrico Caruso")
    add_statement(conn, source="discogs", external_id="rel", credits=(("E. Caruso", "Vocals", p, "vocal"),))
    add_statement(conn, source="dnb", external_id="idn", credits=(("Caruso", "Tenor", None, "vocal"),))
    run_recording_facts(conn)
    conn.commit()
    return p


def test_person_page_lists_derived_disc_with_its_own_name(web, catalogue_db):
    # the DNB entry is found through the carried-over credit, but shows its own "Caruso" (#129)
    p = _caruso_on_two_entries(catalogue_db)
    page = get_person(catalogue_db, p)
    assert page.counts["discs"] == 2
    dnb = next(row for row in page.rows.items if row.disc_id == disc_of(catalogue_db, "dnb", "idn"))
    assert dnb.performers == ("Caruso",) and dnb.derived_performers == ()
    assert dnb.categories == ("vocal",)
    html = web.get(f"/en/person/{p}").get_data(as_text=True)
    assert "Performer from another entry for this recording (Discogs)" not in html


def test_credited_as_lists_only_source_names(catalogue_db):
    # a guard: the derived row's name (the person's name) is not a name the sources wrote
    p = _caruso_on_two_entries(catalogue_db)
    assert "Enrico Caruso" not in get_person(catalogue_db, p).credited_as

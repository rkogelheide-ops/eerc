# Person page: rows, counts, pagination, publication filter, redirects.

import pytest

from catalogue.web.queries.persons import get_person
from tests.catalogue_web_data import add_person, add_statement, closed_source, load_fixtures, person_id


def test_tauber_page_lists_fixture_recordings(web, catalogue_db):
    load_fixtures(catalogue_db)
    pid = person_id(catalogue_db, gnd="118620967")
    html = web.get(f"/de/person/{pid}").get_data(as_text=True)
    assert "Tauber, Richard" in html and "https://d-nb.info/gnd/118620967" in html and 'class="mx"' in html


def _sixty_recordings_and_one_entry(conn) -> int:
    pid = add_person(conn, "Test, Person")
    for i in range(60):
        add_statement(conn, external_id=f"p{i}", matrix_raw=f"Be {i + 1}",
                      recording_key=f"lindstrom|BE|{i + 1}|", year_from=1900 + i % 30,
                      credits=(("Test", "Tenor", pid),))
    add_statement(conn, external_id="u", recording_key=None, link_status=None, link_method=None,
                  credits=(("Test", None, pid),))
    return pid


def test_pagination_and_counts(catalogue_db):
    pid = _sixty_recordings_and_one_entry(catalogue_db)
    p1 = get_person(catalogue_db, pid)
    p2 = get_person(catalogue_db, pid, page=2)
    assert p1.rows.total == 61 and len(p1.rows.items) == 50 and len(p2.rows.items) == 11
    assert p1.counts == {"confirmed": 60, "with_candidates": 60, "entries": 1}
    assert p1.rows.items[0].year_from == 1900 and p2.rows.items[-1].recording_id is None


def test_rows_are_ordered_by_year_then_matrix(catalogue_db):
    pid = _sixty_recordings_and_one_entry(catalogue_db)
    items = get_person(catalogue_db, pid, per_page=100).rows.items
    linked = [r for r in items if r.recording_id is not None]
    assert [r.year_from for r in linked] == sorted(r.year_from for r in linked)
    # Same year 1900: Be 1 and Be 31, matrix key order ("lindstrom|BE|1|" < "lindstrom|BE|31|").
    assert [r.matrix_raw for r in linked[:2]] == ["Be 1", "Be 31"]


def test_row_values_come_from_the_anchor(catalogue_db):
    pid = add_person(catalogue_db, "Singer, A")
    other = add_person(catalogue_db, "Player, B")
    rid, _ = add_statement(catalogue_db, source="discogs", external_id="d1", title="Discogs title",
                           year_from=1912, credits=(("A", "Vocals", pid),))
    add_statement(catalogue_db, source="slub", external_id="s1", title="Holding title", catalog_no="O-1",
                  year_from=1910, link_status="candidate", link_method="matrix_uncertain",
                  credits=(("Singer, A", "Interpret, Tenor", pid), ("Player, B", "Interpret, Klavier", other),
                           ("Komp, C", "Komponist", None)),
                  copy={"institution": "SLUB", "listen_url": "https://example.org/a"})
    page = get_person(catalogue_db, pid)
    (row,) = page.rows.items
    assert row.recording_id == rid and row.title == "Holding title" and row.source_code == "slub"
    assert row.year_from == 1910 and row.catalog_no == "O-1" and row.listen_url == "https://example.org/a"
    assert row.performers == ("Singer, A", "Player, B")
    assert row.status == "confirmed" and row.categories == ("vocal",)
    assert set(page.categories) == {"vocal"} and set(page.credited_as) == {"A", "Singer, A"}


def test_confirmed_only_hides_candidates(catalogue_db):
    pid = add_person(catalogue_db, "Test, Person")
    add_statement(catalogue_db, external_id="c1", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  credits=(("Test", None, pid),))
    add_statement(catalogue_db, external_id="c2", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  link_status="candidate", link_method="matrix_uncertain", credits=(("Test", None, pid),))
    add_statement(catalogue_db, external_id="u", recording_key=None, credits=(("Test", None, pid),))
    full = get_person(catalogue_db, pid)
    assert full.counts == {"confirmed": 1, "with_candidates": 2, "entries": 1}
    assert {r.status for r in full.rows.items} == {"confirmed", "candidate", None}
    filtered = get_person(catalogue_db, pid, confirmed_only=True)
    assert filtered.counts == full.counts and filtered.rows.total == 2
    assert {r.status for r in filtered.rows.items} == {"confirmed", None}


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
    assert page.counts == {"confirmed": 1, "with_candidates": 1, "entries": 0}
    assert [r.matrix_raw for r in page.rows.items] == ["Be 1"] and page.credited_as == ("Test",)


def test_unknown_person_is_none(catalogue_db):
    assert get_person(catalogue_db, 999999) is None


def test_person_page_shows_counts_and_coverage(web, catalogue_db):
    pid = _sixty_recordings_and_one_entry(catalogue_db)
    html = web.get(f"/de/person/{pid}").get_data(as_text=True)
    assert "bestätigt 60 / einschl. ungeprüfter 60 Aufnahmen, dazu 1 Einzeleinträge" in html
    assert "Beruht auf dem, was die Quellen verzeichnen" in html
    assert 'rel="next"' in html and "confirmed=1" in html
    html = web.get(f"/en/person/{pid}?page=2").get_data(as_text=True)
    assert "confirmed 60 / incl. candidates 60 recordings, plus 1 single entries" in html
    assert "Based on what the sources record" in html and "hide unconfirmed links" in html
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
    assert r.status_code == 301 and r.headers["Location"].endswith(f"/en/person/{pid}?confirmed=1")
    assert web.get(r.headers["Location"]).status_code == 200


def test_confirmed_filter_with_only_candidates_has_its_own_empty_state(web, catalogue_db):
    pid = add_person(catalogue_db, "Test, Person")
    add_statement(catalogue_db, source="discogs", external_id="c1", link_status="candidate",
                  credits=(("Test", "Vocals", pid),))
    html = web.get(f"/en/person/{pid}?confirmed=1").get_data(as_text=True)
    assert "No confirmed links." in html and "No published source statements" not in html
    assert f'href="/en/person/{pid}">Show unconfirmed links too.' in html
    html = web.get(f"/de/person/{pid}?confirmed=1").get_data(as_text=True)
    assert "Keine bestätigten Zuordnungen." in html and "Auch ungeprüfte anzeigen." in html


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


def test_confirmed_filter_on_person_with_only_candidates(web, catalogue_db):
    pid = add_person(catalogue_db, "Test, Person")
    add_statement(catalogue_db, external_id="cand", link_status="candidate", link_method="matrix_uncertain",
                  credits=(("Test", None, pid),))
    r = web.get(f"/en/person/{pid}?confirmed=1")
    assert r.status_code == 200 and get_person(catalogue_db, pid, confirmed_only=True).rows.items == ()

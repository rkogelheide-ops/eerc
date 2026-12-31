# Work page: discs linked to a work, grouping, weak marks, parts, publication filter.

import pytest

from catalogue.web.queries.works import get_work
from tests.catalogue_web_data import add_part, add_statement, add_work, closed_source, disc_of, link_work


def _side(conn, ext, n, **kw):
    """One public statement on its own record (disc); returns the mention id."""
    return add_statement(conn, external_id=ext, matrix_raw=f"Be {n}", recording_key=f"lindstrom|BE|{n}|", **kw)[1]


def test_work_lists_public_discs_grouped_by_kind(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "O mio babbino caro", titles=(("O mein teures Väterchen", "variant"),))
    link_work(conn, _side(conn, "a", 1, year_from=1920), w)
    link_work(conn, _side(conn, "b", 2, year_from=1910), w, title_kind="translation")
    page = get_work(conn, w)
    assert [(r.disc_id, r.group) for r in page.rows.items] == [
        (disc_of(conn, "dnb", "a"), "original"), (disc_of(conn, "dnb", "b"), "translation")]
    assert page.groups == ("original", "translation") and page.rows.total == 2
    assert page.also_known_as == ("O mein teures Väterchen",)


def test_disc_counted_once_best_kind_weak_only_if_all_weak(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    m1 = _side(conn, "a", 1)
    m2 = _side(conn, "a", 2)    # second side of the same record
    link_work(conn, m1, w, method="title_only", title_kind="translation", side_uncertain=True)
    link_work(conn, m2, w, method="composer_exact", side_uncertain=True)
    page = get_work(conn, w)
    assert page.rows.total == 1
    assert (page.rows.items[0].group, page.rows.items[0].weak) == ("original", False)


@pytest.mark.parametrize("method", ["title_only", "disc_side_weak"])
def test_weak_disc_marked(catalogue_db, method):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    link_work(conn, _side(conn, "a", 1), w, method=method)
    link_work(conn, _side(conn, "b", 2), w, method="parent_only")
    assert [r.weak for r in get_work(conn, w).rows.items] == [True, True]


def test_rejected_closed_and_withdrawn_not_shown(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    link_work(conn, _side(conn, "a", 1), w, status="rejected")
    link_work(conn, _side(conn, "b", 2, source=closed_source(conn)), w)
    link_work(conn, _side(conn, "c", 3, withdrawn=True), w)
    page = get_work(conn, w)
    assert page is not None and page.rows.total == 0 and page.rows.items == () and page.groups == ()


def test_parts_with_counts_and_parts_only_child(catalogue_db):
    conn = catalogue_db
    opera, act, aria = add_work(conn, "Opera"), add_work(conn, "Act 1"), add_work(conn, "Aria")
    overture, empty = add_work(conn, "Overture"), add_work(conn, "Empty")
    for child, parent in ((act, opera), (aria, act), (overture, opera), (empty, opera)):
        add_part(conn, child, parent)
    link_work(conn, _side(conn, "a", 1), aria)
    link_work(conn, _side(conn, "b", 2), overture)
    assert [(p.title, p.discs) for p in get_work(conn, opera).parts] == [("Overture", 1), ("Act 1", 0)]
    assert [r.title for r in get_work(conn, aria).part_of] == ["Act 1", "Opera"]


def test_part_of_cycle_terminates(catalogue_db):
    conn = catalogue_db
    a, b = add_work(conn, "A"), add_work(conn, "B")
    add_part(conn, a, b)
    add_part(conn, b, a)
    page = get_work(conn, a)
    assert [r.title for r in page.part_of] == ["B"]


def test_parts_and_parents_follow_merged_works(catalogue_db):
    """Duplicate works merged (#172): the survivor lists the parts of the merged parent, a merged
    part shows as its survivor, and a part names the surviving parent."""
    conn = catalogue_db
    old_opera, opera = add_work(conn, "Opera (old)"), add_work(conn, "Opera")
    aria, duet = add_work(conn, "Aria"), add_work(conn, "Duet")
    old_act, act, scene = add_work(conn, "Act (old)"), add_work(conn, "Act"), add_work(conn, "Scene")
    add_part(conn, aria, old_opera)          # only the merged parent has the aria
    add_part(conn, duet, opera)
    add_part(conn, old_act, opera)
    add_part(conn, act, opera)
    add_part(conn, scene, old_act)           # below the merged act only
    link_work(conn, _side(conn, "a", 1), aria)
    link_work(conn, _side(conn, "b", 2), duet)
    link_work(conn, _side(conn, "c", 3), scene)
    conn.execute("insert into work_redirect (old_id, new_id) values (%s, %s), (%s, %s)",
                 (old_opera, opera, old_act, act))
    conn.commit()
    assert sorted((p.title, p.discs) for p in get_work(conn, opera).parts) == [("Act", 0), ("Aria", 1), ("Duet", 1)]
    assert [r.title for r in get_work(conn, aria).part_of] == ["Opera"]
    assert [r.title for r in get_work(conn, scene).part_of] == ["Act", "Opera"]


def test_paging_runs_over_groups(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    for i in range(3):
        link_work(conn, _side(conn, f"o{i}", i + 1, year_from=1900 + i), w)
    for i in range(2):
        link_work(conn, _side(conn, f"t{i}", i + 10, year_from=1900 + i), w, title_kind="translation")
    page2 = get_work(conn, w, page=2, per_page=2)
    assert [r.group for r in page2.rows.items] == ["original", "translation"]
    assert page2.rows.total == 5 and page2.groups == ("original", "translation")


def test_composer_from_person_or_text(catalogue_db):
    from tests.catalogue_web_data import add_person
    conn = catalogue_db
    pid = add_person(conn, "Puccini, Giacomo")
    assert get_work(conn, add_work(conn, "Tosca", composer_person_id=pid)).composer == "Puccini, Giacomo"
    assert get_work(conn, add_work(conn, "Lied", origin="local", composer_text="Grün")).composer == "Grün"


def test_unknown_work_is_none(catalogue_db):
    assert get_work(catalogue_db, 999999) is None


# The page itself (Flask client).

def _gnd_work_with_records(conn):
    from tests.catalogue_web_data import add_person
    pid = add_person(conn, "Puccini, Giacomo")
    w = add_work(conn, "O mio babbino caro", gnd="300122241", composer_person_id=pid, work_type="aria")
    link_work(conn, _side(conn, "a", 1), w)
    link_work(conn, _side(conn, "b", 2), w, title_kind="translation")
    return w, pid


def test_work_page_renders(web, catalogue_db):
    w, pid = _gnd_work_with_records(catalogue_db)
    response = web.get(f"/en/work/{w}")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "O mio babbino caro" in html and "https://d-nb.info/gnd/300122241" in html
    assert f'href="/en/person/{pid}"' in html and "Translated title" in html
    assert "made automatically" in html


def test_local_work_labelled_without_gnd_link(web, catalogue_db):
    w = add_work(catalogue_db, "Mein kleiner grüner Kaktus", origin="local", composer_text="Grün")
    link_work(catalogue_db, _side(catalogue_db, "a", 1), w, method="local")
    html = web.get(f"/en/work/{w}").get_data(as_text=True)
    assert "Found locally" in html and "d-nb.info" not in html


def test_weak_row_marked(web, catalogue_db):
    w = add_work(catalogue_db, "Habanera")
    link_work(catalogue_db, _side(catalogue_db, "a", 1), w, method="title_only")
    assert "matched by title only" in web.get(f"/en/work/{w}").get_data(as_text=True)


def test_parts_listed_with_counts(web, catalogue_db):
    opera, aria = add_work(catalogue_db, "Carmen"), add_work(catalogue_db, "Habanera")
    add_part(catalogue_db, aria, opera)
    link_work(catalogue_db, _side(catalogue_db, "a", 1), aria)
    html = web.get(f"/en/work/{opera}").get_data(as_text=True)
    assert 'id="h-parts"' in html and f'href="/en/work/{aria}"' in html
    aria_html = web.get(f"/en/work/{aria}").get_data(as_text=True)
    assert "Part of" in aria_html and f'href="/en/work/{opera}"' in aria_html


def test_work_without_public_records(web, catalogue_db):
    w = add_work(catalogue_db, "Habanera")
    response = web.get(f"/en/work/{w}")
    assert response.status_code == 200
    assert "No published record is linked to this work yet." in response.get_data(as_text=True)


def test_redirected_work_301_and_cycle_404(web, catalogue_db):
    a, b = add_work(catalogue_db, "A"), add_work(catalogue_db, "B")
    catalogue_db.execute("insert into work_redirect (old_id, new_id) values (%s, %s)", (a + 100, b))
    catalogue_db.commit()
    response = web.get(f"/en/work/{a + 100}")
    assert response.status_code == 301 and response.headers["Location"].endswith(f"/en/work/{b}")
    catalogue_db.execute("insert into work_redirect (old_id, new_id) values (%s, %s), (%s, %s)", (a, b, b, a))
    catalogue_db.commit()
    assert web.get(f"/en/work/{a}").status_code == 404


def test_neutral_work_url_redirects_to_language(web, catalogue_db):
    w = add_work(catalogue_db, "Habanera")
    response = web.get(f"/work/{w}")
    assert response.status_code == 302 and f"/work/{w}" in response.headers["Location"]


def test_unknown_work_404(web, catalogue_db):
    assert web.get("/en/work/999999").status_code == 404


def test_work_page_in_german(web, catalogue_db):
    w, _pid = _gnd_work_with_records(catalogue_db)
    html = web.get(f"/de/work/{w}").get_data(as_text=True)
    assert "Werk" in html and "Translated title" not in html


def test_arrangement_links_get_their_own_group(web, catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    link_work(conn, _side(conn, "a", 1), w)
    link_work(conn, _side(conn, "b", 2), w, title_kind="arrangement")
    page = get_work(conn, w)
    assert [r.group for r in page.rows.items] == ["original", "arrangement"]
    assert "Arrangements" in web.get(f"/en/work/{w}").get_data(as_text=True)


# Years estimated from catalogue-number neighbours (#227).

def _estimated_work(conn):
    from rebuild.stage_b_estimates import run_year_estimates
    from tests.catalogue_web_data import add_numbered_disc
    work = add_work(conn, "Vier Worte", gnd="w-est")
    for i, (n, y) in enumerate([(24392, 1907), (24450, 1908), (24512, 1908)]):
        add_numbered_disc(conn, f"n{i}", n, y, title="Other")
    link_work(conn, add_numbered_disc(conn, "t", 24428)[1], work)
    link_work(conn, add_numbered_disc(conn, "o", 30000, 1911)[1], work)   # far from the others: no neighbour
    run_year_estimates(conn)
    conn.commit()   # the web client reads through its own connection
    return work


def test_work_list_shows_estimate_with_its_basis(web, catalogue_db):
    work = _estimated_work(catalogue_db)
    html = web.get(f"/en/work/{work}").get_data(as_text=True)
    assert "ca. 1908" in html
    assert "Estimated from 3 dated records with catalogue numbers 24392–24512 (1907–1908)" in html


def test_work_list_own_year_has_no_estimate_and_sorts_with_estimates(catalogue_db):
    work = _estimated_work(catalogue_db)
    rows = get_work(catalogue_db, work).rows.items
    assert [(r.year_from, r.estimate.year if r.estimate else None) for r in rows] == [(None, 1908), (1911, None)]


# The recording year from other mentions of the same recording (#129).

def _recording_years(conn):
    from rebuild.stage_b_years import run_recording_years
    run_recording_years(conn)
    conn.commit()   # the web client reads through its own connection


def test_work_list_shows_derived_year_with_marker(web, catalogue_db):
    work = add_work(catalogue_db, "Vier Worte", gnd="w-derived")
    _, m = add_statement(catalogue_db, source="dnb", external_id="d1")              # no own year
    link_work(catalogue_db, m, work)
    add_statement(catalogue_db, source="discogs", external_id="d2", year_from=1907)  # other disc, same recording
    _recording_years(catalogue_db)
    [row] = get_work(catalogue_db, work).rows.items
    assert (row.year_from, row.year_to, row.year_source) == (1907, None, "Discogs")
    html = web.get(f"/en/work/{work}").get_data(as_text=True)
    assert "Year from another entry for this recording (Discogs)" in html
    html = web.get(f"/de/work/{work}").get_data(as_text=True)
    assert "Jahr aus einem anderen Eintrag dieser Aufnahme (Discogs)" in html


def test_own_year_wins_over_earlier_recording_year(web, catalogue_db):
    work = add_work(catalogue_db, "Vier Worte", gnd="w-own")
    _, m = add_statement(catalogue_db, source="dnb", external_id="o1", year_from=1910)
    link_work(catalogue_db, m, work)
    add_statement(catalogue_db, source="discogs", external_id="o2", year_from=1907)
    _recording_years(catalogue_db)
    [row] = get_work(catalogue_db, work).rows.items
    assert (row.year_from, row.year_source) == (1910, None)
    assert "another entry" not in web.get(f"/en/work/{work}").get_data(as_text=True)


def test_recording_year_range_and_order_with_own_years_and_estimates(catalogue_db):
    work = add_work(catalogue_db, "Vier Worte", gnd="w-order")
    _, derived = add_statement(catalogue_db, source="dnb", external_id="r1")          # recording year 1907-1909
    add_statement(catalogue_db, source="bnf", external_id="r2", year_from=1907, year_to=1909)
    link_work(catalogue_db, derived, work)
    link_work(catalogue_db, _side(catalogue_db, "own", 2, year_from=1905), work)
    estimated = _side(catalogue_db, "est", 3)
    link_work(catalogue_db, estimated, work)
    for mid, year in ((derived, 1912), (estimated, 1908)):   # the recording year beats the estimate
        catalogue_db.execute(
            "insert into record_year_estimate (source_record_id, year, neighbours, year_lo, year_hi, number_lo,"
            " number_hi, catalog_key) select source_record_id, %s, 3, %s, %s, 1, 2, 'k' from mention where id = %s",
            (year, year, year, mid))
    _recording_years(catalogue_db)
    rows = get_work(catalogue_db, work).rows.items
    assert [(r.year_from, r.year_to, r.year_source, r.estimate.year if r.estimate else None) for r in rows] == [
        (1905, 1905, None, None), (1907, 1909, "Bibliothèque nationale de France", None), (None, None, None, 1908)]


def test_recording_year_of_the_other_side_is_not_shown(catalogue_db):
    # Review finding: the derived year must come from a recording the work is on, not from the
    # other side of the disc (another recording).
    work = add_work(catalogue_db, "Vier Worte", gnd="w-side")
    _, a = add_statement(catalogue_db, source="dnb", external_id="two", matrix_raw="Be 1", recording_key="lindstrom|BE|1|")
    add_statement(catalogue_db, source="dnb", external_id="two", matrix_raw="Be 2", recording_key="lindstrom|BE|2|")
    add_statement(catalogue_db, source="discogs", external_id="other", matrix_raw="Be 2",
                  recording_key="lindstrom|BE|2|", year_from=1905)
    link_work(catalogue_db, a, work)
    _recording_years(catalogue_db)
    [row] = get_work(catalogue_db, work).rows.items
    assert (row.year_from, row.year_source) == (None, None)


def test_placeholder_composer_has_no_link(web, catalogue_db):
    # A work whose composer is a placeholder shows its text, not a person link (#162).
    from tests.catalogue_web_data import add_person
    pid = add_person(catalogue_db, "Traditional", wikidata="Q56260622", kind="placeholder")
    w = add_work(catalogue_db, "Stille Nacht", composer_person_id=pid, composer_text="Volksweise")
    link_work(catalogue_db, _side(catalogue_db, "a", 1), w)
    work = get_work(catalogue_db, w)
    assert work.composer == "Volksweise" and work.composer_person_id is None
    html = web.get(f"/en/work/{w}").get_data(as_text=True)
    assert "Volksweise" in html and f"/person/{pid}" not in html
    hits = web.get("/en/search?q=Stille+Nacht").get_data(as_text=True)
    assert f"/person/{pid}" not in hits


# --- discs linked through another entry of the same recording (#129) ---

def _derived_link(conn, method="composer_exact", title_kind="translation", composer=None):
    from rebuild.stage_b_facts import run_recording_facts

    w = add_work(conn, "La donna è mobile", composer_person_id=composer)
    _, giver = add_statement(conn, source="discogs", external_id="rel")
    link_work(conn, giver, w, method=method, title_kind=title_kind)
    add_statement(conn, source="dnb", external_id="idn")
    run_recording_facts(conn)
    conn.commit()
    return w


def test_work_page_lists_derived_disc_marked(web, catalogue_db):
    w = _derived_link(catalogue_db)
    page = get_work(catalogue_db, w)
    rows = {r.disc_id: r for r in page.rows.items}
    dnb = rows[disc_of(catalogue_db, "dnb", "idn")]
    assert page.rows.total == 2 and dnb.group == "translation" and dnb.link_source == "Discogs"
    assert rows[disc_of(catalogue_db, "discogs", "rel")].link_source is None
    html = web.get(f"/en/work/{w}").get_data(as_text=True)
    assert "Work from another entry for this recording (Discogs)" in html


def test_derived_weak_link_stays_weak(catalogue_db):
    w = _derived_link(catalogue_db, method="title_only")
    dnb = next(r for r in get_work(catalogue_db, w).rows.items if r.disc_id == disc_of(catalogue_db, "dnb", "idn"))
    assert dnb.weak


def test_person_works_counts_derived_disc(catalogue_db):
    from catalogue.web.queries.works import person_works
    from tests.catalogue_web_data import add_person

    verdi = add_person(catalogue_db, "Giuseppe Verdi")
    w = _derived_link(catalogue_db, composer=verdi)
    assert [(c.id, c.discs) for c in person_works(catalogue_db, verdi)] == [(w, 2)]

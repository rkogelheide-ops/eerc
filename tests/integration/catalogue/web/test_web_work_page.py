# Work page: discs linked to a work, grouping, weak marks, parts, publication filter.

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


def test_weak_disc_marked(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    link_work(conn, _side(conn, "a", 1), w, method="title_only")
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

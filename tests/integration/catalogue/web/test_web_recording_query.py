# Recording query layer: statements, anchor, public filter, redirects, couplings.

from catalogue.matrix import normalize_matrix
from catalogue.web.queries.common import like_pattern, page_number, resolve_id
from catalogue.web.queries.recordings import get_recording, recording_by_matrix
from tests.catalogue_web_data import add_statement, closed_source, disc_of, load_fixtures, recording_of_dnb


def new_recordings(conn, n):
    ids = [conn.execute("insert into recording (matrix_key, family, number) values (%s, 'generic', %s)"
                        " returning id", (f"test|{i}", str(i))).fetchone()["id"] for i in range(n)]
    conn.commit()
    return ids


def test_fixture_recording_joins_slub_and_dnb(catalogue_db):
    load_fixtures(catalogue_db)
    rid = recording_of_dnb(catalogue_db, "380749696")
    page = get_recording(catalogue_db, rid)
    assert {s.source_code for s in page.statements} >= {"slub", "dnb"}
    assert page.anchor.source_kind == "holding"
    slub = next(s for s in page.statements if s.source_code == "slub")
    assert slub.copies[0].rism_siglum == "D-Dl"
    assert slub.copies[0].listen_url.startswith("https://www.deutsche-digitale-bibliothek.de/item/")
    tauber = [c for s in page.statements for c in s.credits if c.person_name == "Tauber, Richard"]
    assert tauber and tauber[0].category == "vocal"


def test_anchor_prefers_manual_then_holding(catalogue_db):
    add_statement(catalogue_db, source="discogs", external_id="1", link_status="candidate")
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="2")
    assert get_recording(catalogue_db, rid).anchor.source_code == "dnb"
    add_statement(catalogue_db, source="discogs", external_id="3", link_method="manual")
    assert get_recording(catalogue_db, rid).anchor.external_id == "3"


def test_page_properties(catalogue_db):
    rid, _ = add_statement(catalogue_db, source="discogs", external_id="1", matrix_raw="Be 7123-2",
                           link_status="candidate", year_from=1930)
    add_statement(catalogue_db, source="dnb", external_id="2", year_from=1928)
    page = get_recording(catalogue_db, rid)
    assert page.year_from == 1928
    assert page.spellings == ("Be 7123-2",)
    assert [s.source_code for s in page.preserved] == ["dnb"]
    assert [s.source_code for s in page.documented] == ["discogs"]


def test_unpublished_and_withdrawn_statements_hidden(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a")
    add_statement(catalogue_db, source=closed_source(catalogue_db), external_id="b")
    add_statement(catalogue_db, external_id="c", withdrawn=True)
    assert [s.external_id for s in get_recording(catalogue_db, rid).statements] == ["a"]


def test_orphan_recording_has_no_statements(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="w", withdrawn=True)
    page = get_recording(catalogue_db, rid)
    assert page is not None and page.statements == ()
    assert page.anchor is None and page.year_from is None and page.spellings == ()


def test_missing_recording_is_none(catalogue_db):
    assert get_recording(catalogue_db, 999) is None


def test_split_gives_see_also(catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="s1", recording_key="lindstrom|BE|1|")
    b, _ = add_statement(catalogue_db, external_id="s2", recording_key="lindstrom|BE|2|")
    catalogue_db.execute("insert into recording_split (from_id, to_id) values (%s, %s)", (a, b))
    catalogue_db.commit()
    assert get_recording(catalogue_db, a).see_also == (b,)
    assert get_recording(catalogue_db, b).see_also == ()


def test_discs_with_other_sides(catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                         catalog_no="O-1")
    b, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                         catalog_no="O-1")
    add_statement(catalogue_db, source="bnf", external_id="y", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                  label="Odéon", catalog_no="281559")
    discs = get_recording(catalogue_db, a).discs
    assert [(d.label, d.catalog_no, d.source_name) for d in discs] == [
        ("Odeon", "O-1", "Deutsche Nationalbibliothek"), ("Odéon", "281559", "Bibliothèque nationale de France")]
    assert [s.id for s in discs[0].other_sides] == [b] and discs[1].other_sides == ()
    other = discs[0].other_sides[0]
    assert (other.matrix_raw, other.label, other.title) == ("Be 2", "Odeon", "Vier Worte")


def test_coupling_ignores_withdrawn_record(catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                         withdrawn=True)
    add_statement(catalogue_db, external_id="x", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                  withdrawn=True)
    assert get_recording(catalogue_db, a).discs == ()


def test_redirect_chain_resolves_to_last(catalogue_db):
    r1, r2, r3 = new_recordings(catalogue_db, 3)
    catalogue_db.execute("insert into recording_redirect (old_id, new_id) values (%s, %s), (%s, %s)",
                         (r1, r2, r2, r3))
    catalogue_db.commit()
    assert resolve_id(catalogue_db, "recording_redirect", r1) == r3
    assert resolve_id(catalogue_db, "recording_redirect", r3) == r3


def test_redirect_cycle_gives_none(catalogue_db):
    r1, r2 = new_recordings(catalogue_db, 2)
    catalogue_db.execute("insert into recording_redirect (old_id, new_id) values (%s, %s), (%s, %s)",
                         (r1, r2, r2, r1))
    catalogue_db.commit()
    assert resolve_id(catalogue_db, "recording_redirect", r1) is None


def test_person_redirect(catalogue_db):
    keep = catalogue_db.execute("insert into person (name) values ('A') returning id").fetchone()["id"]
    catalogue_db.execute("insert into person_redirect (old_id, new_id) values (%s, %s)", (keep + 100, keep))
    catalogue_db.commit()
    assert resolve_id(catalogue_db, "person_redirect", keep + 100) == keep


def test_recording_by_matrix(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="m", recording_key=normalize_matrix("Odeon", "xxB 8238").key)
    assert recording_by_matrix(catalogue_db, "Odeon", "xxB 8238") == rid
    assert recording_by_matrix(catalogue_db, "Odeon", "xxB 9999") is None


def test_recording_by_matrix_uses_registry_scope(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="v", matrix_raw="EV 87044", label="Victor",
                           recording_key="label:14|EV|87044|")
    assert recording_by_matrix(catalogue_db, "Victor", "EV 87044") == rid


def test_like_pattern_escapes():
    assert like_pattern("50%_\\") == "%50\\%\\_\\\\%"


def test_page_number():
    assert [page_number(v) for v in (None, "", "x", "0", "-3", "2")] == [1, 1, 1, 1, 1, 2]


def test_page_navigation():
    from catalogue.web.model import Page
    assert (Page((), 1, 50, 0).last_page, Page((), 1, 50, 0).has_next) == (1, False)
    p = Page((), 2, 50, 101)
    assert (p.last_page, p.has_previous, p.has_next) == (3, True, True)
    assert Page((), 3, 50, 101).has_next is False


def test_grouping_verdicts(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a", title="Vier Worte", matrix_uncertain=True)
    add_statement(catalogue_db, source="discogs", external_id="b", title="Vier Worte")
    add_statement(catalogue_db, source="discogs", external_id="c", title="Ave Maria")
    add_statement(catalogue_db, source="discogs", external_id="d", title="Ave Maria", link_method="manual")
    add_statement(catalogue_db, source="discogs", external_id="e", title=None)
    page = get_recording(catalogue_db, rid)
    verdicts = {s.external_id: page.grouping(s) for s in page.statements}
    assert page.anchor.external_id == "d"            # manual comes first in ANCHOR_ORDER
    assert verdicts == {"d": None, "a": "different_title", "b": "different_title", "c": "same_title", "e": None}
    assert next(s for s in page.statements if s.external_id == "a").matrix_uncertain is True
    assert page.anchor.matrix_uncertain is False


def test_grouping_marks_hand_links(catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a", title="Vier Worte")
    add_statement(catalogue_db, source="discogs", external_id="m", title="Ave Maria", link_method="manual")
    add_statement(catalogue_db, source="discogs", external_id="n", title="Ave Maria", link_method="manual")
    page = get_recording(catalogue_db, rid)
    assert [(s.external_id, page.grouping(s)) for s in page.statements] == [
        ("m", None), ("n", "manual"), ("a", "different_title")]


def test_discs_carry_group_key_with_raw_fallback(catalogue_db):
    rid, _ = add_statement(catalogue_db, source="slub", external_id="k1", label="Odeon", catalog_no="O-1")
    add_statement(catalogue_db, source="slub", external_id="k2", label=None, catalog_no=None)
    add_statement(catalogue_db, source="slub", external_id="k3", label=None, catalog_no="X 1.")
    discs = {d.id: d for d in get_recording(catalogue_db, rid).discs}
    k1 = disc_of(catalogue_db, "slub", "k1")
    key = catalogue_db.execute(
        "select ri.catalog_key from record_issue ri join source_record r on r.id = ri.source_record_id"
        " where r.disc_id = %s and ri.catalog_key is not null", (k1,)).fetchone()["catalog_key"]
    assert key and discs[k1].group_key == key
    k2 = disc_of(catalogue_db, "slub", "k2")
    assert discs[k2].group_key == f"disc:{k2}"
    k3 = disc_of(catalogue_db, "slub", "k3")
    assert discs[k3].group_key == f"disc:{k3}"        # half a key never groups unrelated records


def test_group_key_prefers_a_stated_number_over_a_matrix_field_one(catalogue_db):
    # Record m1 states no catalogue number; its only issue comes from the matrix field (#131)
    # and is written first. Record m2 on the same disc states its number: that one groups.
    rid, _ = add_statement(catalogue_db, source="slub", external_id="m1", label="Gramophone", catalog_no=None)
    m1 = catalogue_db.execute("select id, disc_id from source_record where external_id = 'm1'").fetchone()
    catalogue_db.execute(
        "insert into record_issue (source_record_id, position, label_raw, catalog_raw, label_id, family,"
        " catalog_key, catalog_body, kind, normalizer_version)"
        " values (%s, 0, 'Gramophone', '4-32247', 7, 'gramophone', 'label:7||4-32247|', '|4-32247|', 'matrix_field', 't')",
        (m1["id"],))
    add_statement(catalogue_db, source="dnb", external_id="m2", label="Gramophone", catalog_no="GC 2-32607")
    catalogue_db.execute("update source_record set disc_id = %s where external_id = 'm2'", (m1["disc_id"],))
    stated = catalogue_db.execute(
        "select ri.catalog_key from record_issue ri join source_record r on r.id = ri.source_record_id"
        " where r.external_id = 'm2' and ri.catalog_key is not null").fetchone()["catalog_key"]
    discs = {d.id: d for d in get_recording(catalogue_db, rid).discs}
    assert discs[m1["disc_id"]].group_key == stated

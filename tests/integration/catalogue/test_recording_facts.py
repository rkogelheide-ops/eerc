# Performers and works carried across the entries of one recording (build step B8, #129).

from rebuild.stage_b_facts import run_recording_facts
from tests.catalogue_web_data import add_person, add_statement, add_work, link_work


def _performers(conn):
    return [tuple(r.values()) for r in conn.execute(
        "select mention_id, person_id, role_category, origin_mention_id from mention_derived_person order by 1, 2")]


def _works(conn):
    return [tuple(r.values()) for r in conn.execute(
        "select mention_id, work_id, origin_mention_id, title_kind, method from mention_derived_work order by 1, 2")]


def test_performer_goes_to_entry_without_linked_performer(catalogue_db):
    p = add_person(catalogue_db, "Enrico Caruso")
    _, giver = add_statement(catalogue_db, source="discogs", external_id="a",
                             credits=(("Caruso", "Vocals", p, "vocal"),))
    _, receiver = add_statement(catalogue_db, source="dnb", external_id="b",
                                credits=(("Caruso", "Tenor", None, "vocal"),))
    result = run_recording_facts(catalogue_db)
    assert _performers(catalogue_db) == [(receiver, p, "vocal", giver)]
    assert result["derived_performers"] == 1 and result["performer_receivers"] == 1


def test_entry_with_own_linked_performer_receives_nothing(catalogue_db):
    p = add_person(catalogue_db, "Enrico Caruso")
    q = add_person(catalogue_db, "Salvatore Cottone")
    add_statement(catalogue_db, source="discogs", external_id="a", credits=(("Caruso", "Vocals", p, "vocal"),))
    add_statement(catalogue_db, source="dnb", external_id="b", credits=(("Cottone", "Piano", q, "accompanist"),))
    run_recording_facts(catalogue_db)
    assert _performers(catalogue_db) == []


def test_placeholder_is_not_given(catalogue_db):
    p = add_person(catalogue_db, "unbekannter Urheber")
    catalogue_db.execute("update person set kind = 'placeholder' where id = %s", (p,))
    add_statement(catalogue_db, source="discogs", external_id="a", credits=(("?", "Vocals", p, "vocal"),))
    add_statement(catalogue_db, source="dnb", external_id="b")
    run_recording_facts(catalogue_db)
    assert _performers(catalogue_db) == []


def test_candidate_and_withdrawn_neither_give_nor_receive(catalogue_db):
    p = add_person(catalogue_db, "Enrico Caruso")
    add_statement(catalogue_db, source="discogs", external_id="a", link_status="candidate",
                  credits=(("Caruso", "Vocals", p, "vocal"),))
    add_statement(catalogue_db, source="bnf", external_id="w", withdrawn=True,
                  credits=(("Caruso", "Vocals", p, "vocal"),))
    add_statement(catalogue_db, source="dnb", external_id="b")
    add_statement(catalogue_db, source="slub", external_id="c", link_status="candidate")
    run_recording_facts(catalogue_db)
    assert _performers(catalogue_db) == []


def test_work_goes_to_entry_without_work_link_keeping_method(catalogue_db):
    w = add_work(catalogue_db, "La donna è mobile")
    _, giver = add_statement(catalogue_db, source="discogs", external_id="a")
    link_work(catalogue_db, giver, w, method="title_only", title_kind="translation")
    _, receiver = add_statement(catalogue_db, source="dnb", external_id="b")
    result = run_recording_facts(catalogue_db)
    assert _works(catalogue_db) == [(receiver, w, giver, "translation", "title_only")]
    assert result["derived_works"] == 1 and result["work_receivers"] == 1


def test_side_uncertain_link_is_not_given(catalogue_db):
    w = add_work(catalogue_db, "La donna è mobile")
    _, giver = add_statement(catalogue_db, source="discogs", external_id="a")
    link_work(catalogue_db, giver, w, side_uncertain=True)
    add_statement(catalogue_db, source="dnb", external_id="b")
    run_recording_facts(catalogue_db)
    assert _works(catalogue_db) == []


def test_rerun_writes_nothing_and_removed_giver_deletes_rows(catalogue_db):
    p = add_person(catalogue_db, "Enrico Caruso")
    w = add_work(catalogue_db, "La donna è mobile")
    _, giver = add_statement(catalogue_db, source="discogs", external_id="a",
                             credits=(("Caruso", "Vocals", p, "vocal"),))
    link_work(catalogue_db, giver, w)
    add_statement(catalogue_db, source="dnb", external_id="b")
    assert run_recording_facts(catalogue_db)["rows_written"] == 2
    assert run_recording_facts(catalogue_db)["rows_written"] == 0
    catalogue_db.execute("delete from mention_person where mention_id = %s", (giver,))
    catalogue_db.execute("delete from mention_work where mention_id = %s", (giver,))
    assert run_recording_facts(catalogue_db)["rows_written"] == 2
    assert _performers(catalogue_db) == [] and _works(catalogue_db) == []

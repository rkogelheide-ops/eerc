# Performers and works carried across the entries of one recording (build step B8, #129).

from catalogue.recording_facts import person_links_sql, work_links_sql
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


def _setup_derived_performer(conn):
    p = add_person(conn, "Enrico Caruso")
    _, giver = add_statement(conn, source="discogs", external_id="a", credits=(("Caruso", "Vocals", p, "vocal"),))
    _, receiver = add_statement(conn, source="dnb", external_id="b")
    run_recording_facts(conn)
    conn.commit()
    return p, giver, receiver


def _links(conn, mention_id, derived=True):
    return [(r["person_id"], r["derived_from"]) for r in conn.execute(
        f"select person_id, derived_from from {person_links_sql(derived)} l where l.mention_id = %s", (mention_id,))]


def test_read_fragment_names_the_origin_source(catalogue_db):
    p, _, receiver = _setup_derived_performer(catalogue_db)
    assert _links(catalogue_db, receiver) == [(p, "Discogs")]


def test_split_recording_hides_derived_row(catalogue_db):
    p, _, receiver = _setup_derived_performer(catalogue_db)
    other = catalogue_db.execute("insert into recording (matrix_key, family, prefix, number, suffix)"
                                 " values ('x|X|1|', 'x', 'X', '1', '') returning id").fetchone()["id"]
    catalogue_db.execute("update mention set recording_id = %s where id = %s", (other, receiver))
    assert _links(catalogue_db, receiver) == []


def test_withdrawn_or_candidate_origin_hides_derived_row(catalogue_db):
    p, giver, receiver = _setup_derived_performer(catalogue_db)
    catalogue_db.execute("update mention set link_status = 'candidate' where id = %s", (giver,))
    assert _links(catalogue_db, receiver) == []
    catalogue_db.execute("update mention set link_status = 'confirmed' where id = %s", (giver,))
    catalogue_db.execute("update source_record set withdrawn_at = now()"
                         " where id = (select source_record_id from mention where id = %s)", (giver,))
    assert _links(catalogue_db, receiver) == []


def test_no_derived_returns_own_only(catalogue_db):
    p, giver, receiver = _setup_derived_performer(catalogue_db)
    assert _links(catalogue_db, receiver, derived=False) == []
    assert _links(catalogue_db, giver, derived=False) == [(p, None)]


def test_work_fragment_reads_derived_link(catalogue_db):
    w = add_work(catalogue_db, "La donna è mobile")
    _, giver = add_statement(catalogue_db, source="discogs", external_id="a")
    link_work(catalogue_db, giver, w, method="title_only")
    _, receiver = add_statement(catalogue_db, source="dnb", external_id="b")
    run_recording_facts(catalogue_db)
    rows = catalogue_db.execute(f"select work_id, status, method, side_uncertain, derived_from from {work_links_sql()} l"
                                " where l.mention_id = %s", (receiver,)).fetchall()
    assert [tuple(r.values()) for r in rows] == [(w, "candidate", "title_only", False, "Discogs")]
    assert catalogue_db.execute(f"select count(*) n from {work_links_sql(False)} l where l.mention_id = %s",
                                (receiver,)).fetchone()["n"] == 0


def test_sample_files(catalogue_db, tmp_path):
    import csv

    from catalogue.recording_facts import write_sample

    p = add_person(catalogue_db, "Enrico Caruso")
    w = add_work(catalogue_db, "La donna è mobile")
    _, giver = add_statement(catalogue_db, source="discogs", external_id="a",
                             credits=(("Caruso", "Vocals", p, "vocal"),))
    link_work(catalogue_db, giver, w)
    add_statement(catalogue_db, source="dnb", external_id="b", credits=(("Caruso", "Tenor", None, "vocal"),))
    run_recording_facts(catalogue_db)
    catalogue_db.commit()
    assert write_sample(catalogue_db, tmp_path, performers=5, works=5) == {"performers": 1, "works": 1}
    with open(tmp_path / "performers.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows == [{"source": "Deutsche Nationalbibliothek", "matrix": "Be 7123", "own_credits": "Caruso (vocal)",
                     "derived_persons": "Enrico Caruso (vocal)", "origin_source": "Discogs"}]
    with open(tmp_path / "works.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows == [{"source": "Deutsche Nationalbibliothek", "matrix": "Be 7123", "own_works": "",
                     "derived_works": "La donna è mobile", "origin_source": "Discogs"}]


def test_rejected_own_link_blocks_derived_work(catalogue_db):
    # review: a hand rejection on the receiving entry must not come back as a derived link
    w = add_work(catalogue_db, "La donna è mobile")
    _, giver = add_statement(catalogue_db, source="discogs", external_id="a")
    link_work(catalogue_db, giver, w)
    _, receiver = add_statement(catalogue_db, source="dnb", external_id="b")
    link_work(catalogue_db, receiver, w, status="rejected")
    run_recording_facts(catalogue_db)
    assert _works(catalogue_db) == []

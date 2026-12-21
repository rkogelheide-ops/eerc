# Recording year from the confirmed public mentions of a recording (build step B7, #129).

from rebuild.stage_b_years import run_recording_years
from tests.catalogue_web_data import add_statement


def _year(conn, recording_id):
    row = conn.execute("select year_from, year_to, year_mention_id from recording where id = %s",
                       (recording_id,)).fetchone()
    return row["year_from"], row["year_to"], row["year_mention_id"]


def test_earliest_precise_year_of_confirmed_mentions(catalogue_db):
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="a", year_from=1943, year_to=1943)
    _, early = add_statement(catalogue_db, source="dnb", external_id="b", year_from=1938, year_to=1938)
    add_statement(catalogue_db, source="discogs", external_id="c")                             # no year
    add_statement(catalogue_db, source="slub", external_id="d", year_from=1900, year_to=1999)  # vague
    assert run_recording_years(catalogue_db) == {"recording_years": 1, "derived_only": 1}
    assert _year(catalogue_db, rid) == (1938, 1938, early)


def test_candidate_gives_no_year(catalogue_db):
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="a")
    add_statement(catalogue_db, source="bnf", external_id="b", year_from=1907, link_status="candidate")
    run_recording_years(catalogue_db)
    assert _year(catalogue_db, rid) == (None, None, None)


def test_withdrawn_record_gives_no_year(catalogue_db):
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="a")
    add_statement(catalogue_db, source="bnf", external_id="b", year_from=1907, withdrawn=True)
    run_recording_years(catalogue_db)
    assert _year(catalogue_db, rid) == (None, None, None)


def test_range_is_kept_as_range_and_rerun_is_stable(catalogue_db):
    rid, m = add_statement(catalogue_db, source="dnb", external_id="a", year_from=1907, year_to=1909)
    first = run_recording_years(catalogue_db)
    assert run_recording_years(catalogue_db) == first
    assert _year(catalogue_db, rid) == (1907, 1909, m)


def test_one_year_is_stored_with_year_to(catalogue_db):
    rid, m = add_statement(catalogue_db, source="dnb", external_id="a", year_from=1907)
    run_recording_years(catalogue_db)
    assert _year(catalogue_db, rid) == (1907, 1907, m)


def test_mention_years_are_not_written(catalogue_db):
    add_statement(catalogue_db, source="dnb", external_id="a", year_from=1907)
    _, bare = add_statement(catalogue_db, source="bnf", external_id="b")
    run_recording_years(catalogue_db)
    assert catalogue_db.execute("select year_from from mention where id = %s", (bare,)).fetchone()["year_from"] is None

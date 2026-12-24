"""The page check tool for heavy person and work pages (#161)."""

import json
import os

from catalogue.web import pagecheck
from catalogue.web.pagecheck import Case
from tests.catalogue_web_data import add_person, add_statement, add_work, disc_of, link_work


def _caruso_on_two_entries(conn) -> int:
    """Caruso credited on a Discogs entry; the DNB entry of the same recording gets him derived (#129)."""
    from rebuild.stage_b_facts import run_recording_facts

    p = add_person(conn, "Enrico Caruso")
    add_statement(conn, source="discogs", external_id="rel", credits=(("E. Caruso", "Vocals", p, "vocal"),))
    add_statement(conn, source="dnb", external_id="idn", credits=(("Caruso", "Tenor", None, "vocal"),))
    run_recording_facts(conn)
    conn.commit()
    return p


def _work_with_link(conn) -> int:
    w = add_work(conn, "La donna è mobile")
    _, m = add_statement(conn, source="dnb", external_id="w1", recording_key="w|1|", matrix_raw="W 1")
    link_work(conn, m, w)
    conn.commit()
    return w


def _url() -> str:
    return os.environ["CATALOGUE_DATABASE_URL"]


def test_pick_cases_has_page_one_and_last_page(catalogue_db):
    p = _caruso_on_two_entries(catalogue_db)
    w = _work_with_link(catalogue_db)
    cases = pagecheck.pick_cases(catalogue_db)
    assert Case("person", p, 1, "person rank 1") in cases
    assert any(c.kind == "work" and c.id == w and c.page == 1 for c in cases)
    for c in cases:   # every picked id also has its last page (here: page 1 again, so once)
        assert any(o.kind == c.kind and o.id == c.id and o.page == 1 for o in cases)


def test_snapshot_then_compare_is_equal(catalogue_db, tmp_path):
    _caruso_on_two_entries(catalogue_db)
    cases, before = tmp_path / "cases.json", tmp_path / "before.json"
    assert pagecheck.main(["cases", str(cases)], url=_url()) == 0
    assert pagecheck.main(["snapshot", str(cases), str(before)], url=_url()) == 0
    assert pagecheck.main(["compare", str(cases), str(before)], url=_url()) == 0


def test_compare_reports_a_changed_page(catalogue_db, tmp_path, capsys):
    p = _caruso_on_two_entries(catalogue_db)
    cases, before = tmp_path / "cases.json", tmp_path / "before.json"
    pagecheck.main(["cases", str(cases)], url=_url())
    pagecheck.main(["snapshot", str(cases), str(before)], url=_url())
    catalogue_db.execute("update mention set year_from = 1907")
    catalogue_db.commit()
    assert pagecheck.main(["compare", str(cases), str(before)], url=_url()) == 1
    assert f"person {p}" in capsys.readouterr().out


def test_snapshot_covers_derived_only_person(catalogue_db):
    # the DNB disc is reached only through the carried-over credit
    p = _caruso_on_two_entries(catalogue_db)
    out = pagecheck.page_output(catalogue_db, Case("person", p, 1, "x"))
    assert out["counts"] == {"discs": 2}
    assert disc_of(catalogue_db, "dnb", "idn") in [row["disc_id"] for row in out["rows"]["items"]]
    json.dumps(out)   # JSON-safe


def test_profile_lists_every_statement_of_a_person_page(catalogue_db):
    p = _caruso_on_two_entries(catalogue_db)
    statements = pagecheck.profile(catalogue_db, Case("person", p, 1, "x"))
    sqls = [s["sql"] for s in statements]
    assert any(s.startswith("with pm as materialized") for s in sqls)          # PERSON_PAGE_SQL
    assert any(s.startswith("with counts as (select w.id") for s in sqls)      # person_works
    page_sql = next(s for s in statements if s["sql"].startswith("with pm as materialized"))
    assert page_sql["buffers"] > 0 and page_sql["top_node"]["type"] != "Result"
    assert page_sql["top_node"]["exclusive_buffers"] <= page_sql["buffers"]


def test_a_timeout_is_recorded_and_the_next_case_runs(catalogue_db):
    p = _caruso_on_two_entries(catalogue_db)
    catalogue_db.execute("set statement_timeout = 1")
    catalogue_db.execute("create or replace function pg_temp.slow() returns int as 'select 1 from pg_sleep(0.05)' language sql")
    first = pagecheck.page_output(catalogue_db, Case("person", p, 1, "x"), before=lambda conn: conn.execute(
        "select pg_temp.slow()"))
    assert "timeout_at" in first
    catalogue_db.execute("set statement_timeout = 0")
    second = pagecheck.page_output(catalogue_db, Case("person", p, 1, "x"))
    assert second["counts"] == {"discs": 2}


def test_time_page_reads_no_page_cache(catalogue_db):
    p = _caruso_on_two_entries(catalogue_db)
    app = pagecheck.timing_app(_url())
    catalogue_db.execute(
        "insert into page_cache (path, data_version, render_version, body, render_ms)"
        " values (%s, now(), %s, 'CACHED', 1)", (f"/en/person/{p}", app.config["RENDER_VERSION"]))
    catalogue_db.commit()
    result = pagecheck.time_page(app, Case("person", p, 1, "x"))
    assert result["status"] == 200 and result["ms"] >= 0 and not result["cached"]

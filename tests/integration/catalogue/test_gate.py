# Launch gate (issue #178): table rows, raw-text candidates, the held list and the query checks.

import csv

from catalogue.gate import checks as ck
from catalogue.gate.__main__ import run
from catalogue.gate.rows import TABLES
from rebuild.stage_b_estimates import run_year_estimates
from rebuild.stage_b_years import run_recording_years
from tests.catalogue_web_data import add_numbered_disc, add_part, add_person, add_statement, add_work, link_work

HEADER = ["Titel", "Interpret/in", "Jahr", "Mx. Nr.", "Kat. Nr.", "Label"]


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_tables(folder, table_08_rows):
    """All tables the gate reads; only Tab. 8 has rows."""
    for spec in TABLES.values():
        if spec.file:
            with open(folder / spec.file, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(HEADER)
                if spec.file == "table-08.csv":
                    w.writerows(table_08_rows)
    return folder


def donna(conn):
    bollmann = add_person(conn, "Bollmann, Hans Heinz")
    work = add_work(conn, "La donna è mobile", gnd="300166273")
    _, found = add_statement(conn, external_id="d1", recording_key=None, label="Odeon", catalog_no="X 80218",
                             title="O wie so trügerisch", year_from=1908,
                             credits=(("Bollmann, Hans Heinz", "Sänger", bollmann, "vocal"),))
    link_work(conn, found, work)
    # held, but under a label string the keys do not resolve to Zonophone
    _, missed = add_statement(conn, external_id="d2", recording_key=None, label="Disco fonografico ignoto",
                              catalog_no="X-1555", title="La donna è mobile", year_from=1904,
                              credits=(("Caruso, Enrico", "Sänger", None, "vocal"),))
    return missed


ROWS_08 = [
    ["O wie so trügerisch", "Hans Heinz Bollmann", "1908", "", "X 80218", "Odeon"],
    ["La donna è mobile", "Enrico Caruso", "1904", "", "X-1555", "Zonophone"],
    ["La donna è mobile", "Nobody", "1905", "", "99999", "HMV"],
]


def test_rows_found_missed_and_not_held(catalogue_db, tmp_path):
    missed_mention = donna(catalogue_db)
    tables = write_tables(tmp_path, ROWS_08)
    found = {c.id: c for c in run(catalogue_db, tables, tmp_path / "out", None)}

    rows = [r for r in read(tmp_path / "out" / "rows.csv") if r["table"] == "8"]
    assert [r["state"] for r in rows] == ["found", "unchecked", "not_held"]
    assert rows[0]["found_by"] == "catalog" and rows[0]["on_piece"] == "True" and rows[0]["performer_linked"] == "True"

    cands = [c for c in read(tmp_path / "out" / "candidates.csv") if c["table"] == "8"]
    assert [(c["row"], c["mention_id"], c["score"]) for c in cands] == [("2", str(missed_mention), "2")]
    assert found["A1"].status == ck.INCOMPLETE


def test_held_list_turns_a_candidate_into_a_miss(catalogue_db, tmp_path):
    donna(catalogue_db)
    tables = write_tables(tmp_path, ROWS_08)
    held = tmp_path / "held.csv"
    held.write_text("table,row,performer,catalog,verdict,mention_id,note\n8,2,Enrico Caruso,X-1555,held,,\n",
                    encoding="utf-8")
    found = {c.id: c for c in run(catalogue_db, tables, tmp_path / "out", held)}
    assert found["A1"].status == ck.FAIL
    assert "missed although held 1/2" in found["A1"].measured
    assert read(tmp_path / "out" / "candidates.csv") == []


def test_ensemble_check_finds_the_composers_of_its_sides(catalogue_db):
    band = add_person(catalogue_db, "Band of the Coldstream Guards")
    for i, (composer, title) in enumerate([("Sullivan, Arthur", "The Mikado"), ("Sousa, John Philip", "El Capitan"),
                                           ("Sousa, John Philip", "Washington Post")]):
        work = add_work(catalogue_db, title, gnd=f"g{i}", composer_person_id=add_person(catalogue_db, composer))
        _, m = add_statement(catalogue_db, external_id=f"c{i}", recording_key=f"gramophone||{100 + i}|",
                             title=title, year_from=1910, credits=(("Coldstream Guards", "Ensemble", band, "ensemble"),))
        link_work(catalogue_db, m, work)
    c1 = {c.id: c for c in ck.c_checks(catalogue_db)}["C1"]
    assert c1.status == ck.PASS and c1.measured.startswith("Sousa, John Philip (2)")


def test_composer_as_performer_needs_both_roles_on_one_side(catalogue_db):
    leo = add_person(catalogue_db, "Leoncavallo, Ruggiero")
    caruso = add_person(catalogue_db, "Caruso, Enrico")
    add_statement(catalogue_db, external_id="e1", recording_key="gramophone||2181|", title="Mattinata",
                  credits=(("Caruso", "Sänger", caruso, "vocal"), ("Leoncavallo", "Komponist", leo, "composer"),
                           ("Leoncavallo", "Klavier", leo, "accompanist")))
    add_statement(catalogue_db, external_id="e2", recording_key="gramophone||2182|", title="Mattinata",
                  credits=(("Caruso", "Sänger", caruso, "vocal"), ("Leoncavallo", "Komponist", leo, "composer")))
    assert ck.e_case_sides(catalogue_db, r"^leoncavallo, ruggiero", r"mattinata", r"caruso") == 1


def test_year_counts_include_the_parts_of_the_work(catalogue_db):
    whole = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    part = add_work(catalogue_db, "Eine kleine Nachtmusik: Romanze", gnd="x1")
    add_part(catalogue_db, part, whole)
    for i, (year, work) in enumerate([(1925, whole), (1928, part), (1928, part)]):
        _, m = add_statement(catalogue_db, external_id=f"n{i}", recording_key=f"lindstrom|XXB|{7126 + i}|",
                             title="Nachtmusik", year_from=year)
        link_work(catalogue_db, m, work)
    counts = ck.year_counts(catalogue_db, "300108508", 1900, 1930)
    assert counts[1925] == 1 and counts[1928] == 2 and ck.rule_b4(counts)


def test_year_counts_skip_date_ranges(catalogue_db):
    # "19.." is stored as 1900-1999: it must not show as a peak in 1900, it counts as without a year.
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    for i, (start, end) in enumerate([(1928, 1928), (1900, 1999), (1900, 1909), (1928, None)]):
        _, m = add_statement(catalogue_db, external_id=f"r{i}", recording_key=f"lindstrom|XXB|{7200 + i}|",
                             title="Nachtmusik", year_from=start, year_to=end)
        link_work(catalogue_db, m, work)
    counts = ck.year_counts(catalogue_db, "300108508", 1900, 1930)
    assert counts[1900] == 0 and counts[1928] == 2
    assert ck.undated_count(catalogue_db, "300108508") == 2


def test_year_counts_include_estimates(catalogue_db):
    # An undated record counts in the year estimated from its catalogue-number neighbours (#227).
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    for i, n in enumerate((700, 710, 720)):
        add_numbered_disc(catalogue_db, f"e{i}", n, 1928, title="Other")
    _, mid = add_numbered_disc(catalogue_db, "t", 705, title="Nachtmusik")
    link_work(catalogue_db, mid, work)
    run_year_estimates(catalogue_db)
    assert ck.year_counts(catalogue_db, "300108508", 1900, 1930)[1928] == 1
    assert ck.estimated_count(catalogue_db, "300108508", 1900, 1930) == 1
    assert ck.undated_count(catalogue_db, "300108508") == 0


def test_recording_with_an_own_year_ignores_estimates_of_its_other_sides(catalogue_db):
    # Review finding: a recording dated 1908 on one record must not count again in the estimated
    # year of an undated record of the same recording.
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    _, own = add_statement(catalogue_db, external_id="a", recording_key="lindstrom|XXB|1|", title="Nachtmusik",
                           year_from=1908)
    _, bare = add_statement(catalogue_db, source="discogs", external_id="b", recording_key="lindstrom|XXB|1|",
                            title="Nachtmusik")
    for mid in (own, bare):
        link_work(catalogue_db, mid, work)
    record = catalogue_db.execute("select source_record_id from mention where id = %s", (bare,)).fetchone()[
        "source_record_id"]
    catalogue_db.execute("insert into record_year_estimate (source_record_id, year, neighbours, year_lo, year_hi,"
                         " number_lo, number_hi, catalog_key) values (%s, 1910, 3, 1910, 1910, 1, 2, 'k')", (record,))
    counts = ck.year_counts(catalogue_db, "300108508", 1900, 1930)
    assert counts[1908] == 1 and counts[1910] == 0


def test_own_year_wins_over_an_estimate(catalogue_db):
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    rid, mid = add_numbered_disc(catalogue_db, "o", 900, 1928, title="Nachtmusik")
    link_work(catalogue_db, mid, work)
    catalogue_db.execute("insert into record_year_estimate (source_record_id, year, neighbours, year_lo, year_hi,"
                         " number_lo, number_hi, catalog_key) values (%s, 1925, 3, 1925, 1925, 890, 910, 'k')", (rid,))
    counts = ck.year_counts(catalogue_db, "300108508", 1900, 1930)
    assert counts[1928] == 1 and counts[1925] == 0
    assert ck.estimated_count(catalogue_db, "300108508", 1900, 1930) == 0


def _estimate(conn, mention_id, year):
    record = conn.execute("select source_record_id from mention where id = %s", (mention_id,)).fetchone()[
        "source_record_id"]
    conn.execute("insert into record_year_estimate (source_record_id, year, neighbours, year_lo, year_hi,"
                 " number_lo, number_hi, catalog_key) values (%s, %s, 3, %s, %s, 1, 2, 'k')",
                 (record, year, year, year))


def test_year_counts_use_the_recording_year(catalogue_db):
    # #129: a linked side without a year counts in the year another mention of its recording gives.
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    _, linked = add_statement(catalogue_db, source="dnb", external_id="w1", title="Nachtmusik")
    link_work(catalogue_db, linked, work)
    add_statement(catalogue_db, source="bnf", external_id="w2", title="Nachtmusik", year_from=1928)  # not linked
    run_recording_years(catalogue_db)
    assert ck.year_counts(catalogue_db, "300108508", 1900, 1930)[1928] == 1
    assert ck.derived_count(catalogue_db, "300108508", 1900, 1930) == 1
    assert ck.undated_count(catalogue_db, "300108508") == 0


def test_recording_year_range_does_not_count(catalogue_db):
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    _, linked = add_statement(catalogue_db, source="dnb", external_id="w3", title="Nachtmusik")
    link_work(catalogue_db, linked, work)
    add_statement(catalogue_db, source="bnf", external_id="w4", title="Nachtmusik", year_from=1927, year_to=1929)
    run_recording_years(catalogue_db)
    assert sum(ck.year_counts(catalogue_db, "300108508", 1900, 1930).values()) == 0
    assert ck.undated_count(catalogue_db, "300108508") == 1


def test_candidate_side_gets_no_recording_year(catalogue_db):
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    add_statement(catalogue_db, source="bnf", external_id="c1", title="Nachtmusik", year_from=1928)
    _, linked = add_statement(catalogue_db, source="dnb", external_id="c2", title="Nachtmusik",
                              link_status="candidate")
    link_work(catalogue_db, linked, work)
    run_recording_years(catalogue_db)
    assert sum(ck.year_counts(catalogue_db, "300108508", 1900, 1930).values()) == 0


def test_own_year_beats_an_earlier_recording_year(catalogue_db):
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    _, linked = add_statement(catalogue_db, source="dnb", external_id="o1", title="Nachtmusik", year_from=1910)
    link_work(catalogue_db, linked, work)
    add_statement(catalogue_db, source="bnf", external_id="o2", title="Nachtmusik", year_from=1907)
    run_recording_years(catalogue_db)
    counts = ck.year_counts(catalogue_db, "300108508", 1900, 1930)
    assert counts[1910] == 1 and counts[1907] == 0
    assert ck.derived_count(catalogue_db, "300108508", 1900, 1930) == 0


def test_recording_year_beats_an_estimate(catalogue_db):
    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    _, linked = add_statement(catalogue_db, source="dnb", external_id="e1", title="Nachtmusik")
    link_work(catalogue_db, linked, work)
    _estimate(catalogue_db, linked, 1912)
    add_statement(catalogue_db, source="bnf", external_id="e2", title="Nachtmusik", year_from=1907)
    run_recording_years(catalogue_db)
    counts = ck.year_counts(catalogue_db, "300108508", 1900, 1930)
    assert counts[1907] == 1 and counts[1912] == 0
    assert ck.estimated_count(catalogue_db, "300108508", 1900, 1930) == 0
    assert ck.derived_count(catalogue_db, "300108508", 1900, 1930) == 1


# --- performers and works from another entry of the same recording (#129) ---

def test_gate_counts_derived_performer(catalogue_db, tmp_path):
    from rebuild.stage_b_facts import run_recording_facts

    bollmann = add_person(catalogue_db, "Bollmann, Hans Heinz")
    work = add_work(catalogue_db, "La donna è mobile", gnd="300166273")
    _, found = add_statement(catalogue_db, source="dnb", external_id="d1", label="Odeon", catalog_no="X 80218",
                             title="O wie so trügerisch", year_from=1908)
    link_work(catalogue_db, found, work)
    add_statement(catalogue_db, source="discogs", external_id="r1", label="Odeon", catalog_no="O 1",
                  credits=(("Hans Heinz Bollmann", "Vocals", bollmann, "vocal"),))
    run_recording_facts(catalogue_db)
    catalogue_db.commit()
    tables = write_tables(tmp_path, ROWS_08[:1])

    def linked(derived):
        run(catalogue_db, tables, tmp_path / str(derived), None, derived=derived)
        return [r for r in read(tmp_path / str(derived) / "rows.csv") if r["table"] == "8"][0]["performer_linked"]

    assert linked(True) == "True" and linked(False) == "False"


def test_gate_b_counts_derived_work_side(catalogue_db):
    from rebuild.stage_b_facts import run_recording_facts

    work = add_work(catalogue_db, "Eine kleine Nachtmusik", gnd="300108508")
    _, linked = add_statement(catalogue_db, source="discogs", external_id="w1", title="Nachtmusik")
    link_work(catalogue_db, linked, work)
    add_statement(catalogue_db, source="dnb", external_id="w2", title="Nachtmusik", year_from=1928)  # not linked
    run_recording_facts(catalogue_db)
    assert ck.year_counts(catalogue_db, "300108508", 1900, 1930)[1928] == 1
    assert ck.year_counts(catalogue_db, "300108508", 1900, 1930, derived=False)[1928] == 0

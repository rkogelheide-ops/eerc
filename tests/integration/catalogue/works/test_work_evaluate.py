# Recall against the owner's test list and precision samples (catalogue.works.evaluate).

import csv

import pytest

from catalogue.works import evaluate
from tests.works_helpers import gnd_work, import_sides, link_works, record

PUCCINI = [("Puccini, Giacomo", "Komponist")]


def write_testlist(tmp_path, rows):
    path = tmp_path / "testlist.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["piece", "work_hint", "source", "external_id", "matrix_raw"])
        writer.writerows(rows)
    return path


def babbino_list(tmp_path, ids):
    return write_testlist(tmp_path, [("babbino", "O mio babbino caro (Puccini)", "discogs", i, "") for i in ids])


def test_recall_counts_found_and_missed(catalogue_db, tmp_path):
    conn = catalogue_db
    import_sides(conn, record("a", "O mio babbino caro", PUCCINI), record("b", "O mein teures Väterchen", PUCCINI),
                 record("c", "Lauretta singt"))
    link_works(conn, tmp_path / "gnd")
    report = evaluate.recall(conn, babbino_list(tmp_path, ["a", "b", "c"]))
    [piece] = report.pieces
    assert (piece.piece, piece.work_id, piece.expected, piece.found) == ("babbino", gnd_work(conn, "300122241"), 3, 2)
    assert [m["external_id"] for m in piece.missed] == ["c"] and piece.missed[0]["title"] == "Lauretta singt"
    assert round(report.percent) == 67
    text = evaluate.render(report)
    assert "67 %" in text and "Lauretta singt" in text and "90 %" in text


def test_recall_counts_part_of_links_as_found(catalogue_db, tmp_path):
    conn = catalogue_db
    import_sides(conn, record("a", "O mio babbino caro", PUCCINI), record("b", "O mio babbino caro", PUCCINI),
                 record("d", "Gianni Schicchi : Lauretta-Arie", PUCCINI))
    link_works(conn, tmp_path / "gnd")
    report = evaluate.recall(conn, babbino_list(tmp_path, ["a", "b", "d"]))
    assert report.pieces[0].found == 3


def test_recall_reports_unknown_test_rows(gnd_loaded, tmp_path):
    conn = gnd_loaded
    report = evaluate.recall(conn, babbino_list(tmp_path, ["nope"]))
    assert report.pieces[0].found == 0 and report.pieces[0].missed[0]["title"] is None


def test_sample_shows_context_rows(catalogue_db, tmp_path):
    conn = catalogue_db
    import_sides(conn, record("a", "O mio babbino caro", PUCCINI))
    link_works(conn, tmp_path / "gnd")
    [case] = evaluate.sample(conn, "composer_exact")
    assert (case.source, case.external_id, case.side_title) == ("discogs", "a", "O mio babbino caro")
    assert case.credits == ["Puccini, Giacomo (Komponist)"]
    assert case.work_title == "O mio babbino caro" and case.parent_chain == ["Gianni Schicchi", "Il trittico"]
    assert "O mein teures Väterchen" in case.variant_titles and case.anchor == "gnd 300122241"
    assert "Il trittico" in evaluate.render_samples([case])


def test_rematch_counts_a_side_moved_from_the_whole_work_to_its_part(catalogue_db, tmp_path):
    conn = catalogue_db
    import_sides(conn, record("a", "O mio babbino caro", PUCCINI), record("b", "O mio babbino caro", PUCCINI))
    link_works(conn, tmp_path / "gnd")
    aria, opera = gnd_work(conn, "300122241"), conn.execute(
        "select id from work where title = 'Gianni Schicchi'").fetchone()["id"]
    # side a as an older rule left it: on the opera only
    conn.execute("update mention_work set work_id = %s where work_id = %s and mention_id ="
                 " (select m.id from mention m join source_record r on r.id = m.source_record_id"
                 " where r.external_id = 'a')", (opera, aria))
    report = evaluate.rematch(conn, scope="parts")
    assert report.sides == 1
    assert report.moved == {("composer_exact", "composer_exact"): 1}
    [case] = report.cases
    assert (case.external_id, case.side_title, case.old_works, case.new_works) == (
        "a", "O mio babbino caro", ["Gianni Schicchi"], ["O mio babbino caro"])
    assert "O mio babbino caro" in evaluate.render_rematch(report)


def test_rematch_leaves_unchanged_sides_out(catalogue_db, tmp_path):
    conn = catalogue_db
    import_sides(conn, record("a", "O mio babbino caro", PUCCINI))
    link_works(conn, tmp_path / "gnd")
    report = evaluate.rematch(conn, scope="all")
    assert report.sides == 1 and report.moved == {} and report.cases == []


@pytest.mark.parametrize("method", ["recording", "disc_side"])
@pytest.mark.parametrize("scope", ["all", "local"])
def test_rematch_compares_with_the_link_before_the_move(catalogue_db, tmp_path, scope, method):
    """A link moved by B5d (#365, #381) is no difference: the original one is compared."""
    conn = catalogue_db
    title, composer = "Mein kleiner grüner Kaktus", [("Bernhard Grün", "Komponist")]
    if scope == "all":
        title, composer = "O mio babbino caro", PUCCINI
    import_sides(conn, record("a", title, composer), record("b", title, composer))
    link_works(conn, tmp_path / "gnd")
    other = conn.execute("select id from work where title = 'Gianni Schicchi'").fetchone()["id"]
    conn.execute("update mention_work set status = 'rejected'")
    conn.execute("insert into mention_work (mention_id, work_id, status, method, segment, build_version)"
                 " select mention_id, %s, 'candidate', %s, segment, 'test' from mention_work", (other, method))
    report = evaluate.rematch(conn, scope=scope)
    assert report.sides == 2 and report.moved == {}

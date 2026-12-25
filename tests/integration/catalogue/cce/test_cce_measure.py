# The read-only CCE measurement against the catalogue (catalogue.cce.measure, #71).

from catalogue.cce.measure import render, run
from catalogue.cce.model import Entry, Person
from catalogue.cce.snapshot import SNAPSHOT_FILE, ParseResult, write
from tests.works_helpers import import_sides, link_works, record

DREYER = [("Dreyer", "Composed By")]


def _snapshot(tmp_path):
    e = Entry("catalogofcopyrig243libr#14110", "catalogofcopyrig243libr", 1929, (14110,), "One sweet kiss", None,
              [Person("Al Jolson", "words_and_music", None), Person("Dave Dreyer", "words_and_music", None)],
              "E pub.", "6530", "1929-06-04", "Irving Berlin, inc., New York")
    e.persons[1].full_name = "David Dreyer"
    write(ParseResult([e], [], [], [("Billy Male", "William Male")], None), tmp_path)
    return tmp_path / SNAPSHOT_FILE


def _sides(conn, tmp_path):
    import_sides(conn, record("a", "One Sweet Kiss", DREYER, label="Victor"),
                 record("b", "One Sweet Kiss", [("Irving Berlin", "Composed By")], label="Victor"),
                 record("c", "One Sweet Kiss", DREYER, label="Odeon"),
                 record("d", "Something else", [("Billy Male", "Composed By")], label="Brunswick"))
    link_works(conn, tmp_path / "gnd", lines=[])


def _row_counts(conn):
    return {t: conn.execute(f'select count(*) n from "{t}"').fetchone()["n"] for t in (
        "work", "work_title", "mention_work", "mention_no_work", "person", "mention_person")}


def test_measure_counts_us_side_with_local_work(catalogue_db, tmp_path):
    _sides(catalogue_db, tmp_path)
    r = run(catalogue_db, _snapshot(tmp_path))
    assert r.group_counts["us"]["local"] == 3
    assert r.group_counts["us"]["local_matched"] == 1
    assert r.group_counts["us"]["local_title_only"] == 1
    assert r.group_counts["other"]["local_matched"] == 1
    assert r.local_works_anchored >= 1
    assert r.pseudonyms == (1, 1)            # "Billy Male" occurs in the credits
    assert r.full_names == (1, 1)            # "Dreyer" on the side, "David Dreyer" in the CCE


def test_measure_writes_nothing(catalogue_db, tmp_path):
    _sides(catalogue_db, tmp_path)
    before = _row_counts(catalogue_db)
    run(catalogue_db, _snapshot(tmp_path))
    assert _row_counts(catalogue_db) == before


def test_render_lists_examples(catalogue_db, tmp_path):
    _sides(catalogue_db, tmp_path)
    md = render(run(catalogue_db, _snapshot(tmp_path)), "QUALITY")
    assert "One Sweet Kiss" in md and "catalogofcopyrig243libr#14110" in md and "QUALITY" in md


def test_sample_limits_sides(catalogue_db, tmp_path):
    _sides(catalogue_db, tmp_path)
    assert run(catalogue_db, _snapshot(tmp_path), sample=2).sides == 2


def test_measure_finds_duplicate_local_works(catalogue_db, tmp_path):
    import_sides(catalogue_db, record("a", "One Sweet Kiss", DREYER, label="Victor"),
                 record("e", "One sweet kiss", [("Al Jolson", "Composed By")], label="Victor"))
    link_works(catalogue_db, tmp_path / "gnd", lines=[])
    r = run(catalogue_db, _snapshot(tmp_path))
    assert r.identification["us"]["duplicate_pieces"] == {"local+local": 1}
    assert r.identification["us"]["confirmed_local"] == 2
    assert "Work identification" in render(r, "")


def test_testlist_recall_with_cce(catalogue_db, tmp_path):
    from catalogue.cce.identify import testlist_recall
    from catalogue.cce.match import CceIndex
    from catalogue.cce.pieces import group
    from catalogue.cce.snapshot import read
    import_sides(catalogue_db, record("a", "One Sweet Kiss", DREYER, label="Victor"),
                 record("e", "One sweet kiss", [("Al Jolson", "Composed By")], label="Victor"))
    link_works(catalogue_db, tmp_path / "gnd", lines=[])
    csv = tmp_path / "testlist.csv"
    csv.write_text("piece,work_hint,source,external_id,matrix_raw\n"
                   "kiss,One sweet kiss,discogs,a,\nkiss,One sweet kiss,discogs,e,\n", encoding="utf-8")
    index = CceIndex.from_pieces(group(list(read(_snapshot(tmp_path), lean=True))))
    assert testlist_recall(catalogue_db, index, csv) == [
        {"piece": "kiss", "sides": 2, "found": 1, "found_with_cce": 2}]

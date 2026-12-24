# The read-only CCE measurement against the catalogue (catalogue.cce.measure, #71).

from catalogue.cce.measure import render, run
from catalogue.cce.model import Entry, Person
from catalogue.cce.snapshot import SNAPSHOT_FILE, ParseResult, write
from catalogue.works import build
from tests.works_helpers import import_sides, record

DREYER = [("Dreyer", "Composed By")]


def _snapshot(tmp_path):
    e = Entry("catalogofcopyrig243libr#14110", "catalogofcopyrig243libr", 1929, (14110,), "One sweet kiss", None,
              [Person("Al Jolson", "words_and_music", None), Person("Dave Dreyer", "words_and_music", None)],
              "E pub.", "6530", "1929-06-04", "Irving Berlin, inc., New York")
    e.persons[1].full_name = "David Dreyer"
    write(ParseResult([e], [], [], [("Billy Male", "William Male")], None), tmp_path)
    return tmp_path / SNAPSHOT_FILE


def _sides(conn):
    import_sides(conn, record("a", "One Sweet Kiss", DREYER, label="Victor"),
                 record("b", "One Sweet Kiss", [("Irving Berlin", "Composed By")], label="Victor"),
                 record("c", "One Sweet Kiss", DREYER, label="Odeon"),
                 record("d", "Something else", [("Billy Male", "Composed By")], label="Brunswick"))
    build.build_works(conn)


def _row_counts(conn):
    return {t: conn.execute(f'select count(*) n from "{t}"').fetchone()["n"] for t in (
        "work", "work_title", "mention_work", "mention_no_work", "person", "mention_person")}


def test_measure_counts_us_side_with_local_work(catalogue_db, tmp_path):
    _sides(catalogue_db)
    r = run(catalogue_db, _snapshot(tmp_path))
    assert r.group_counts["us"]["local"] == 3
    assert r.group_counts["us"]["local_matched"] == 1
    assert r.group_counts["us"]["local_title_only"] == 1
    assert r.group_counts["other"]["local_matched"] == 1
    assert r.local_works_anchored >= 1
    assert r.pseudonyms == (1, 1)            # "Billy Male" occurs in the credits
    assert r.full_names == (1, 1)            # "Dreyer" on the side, "David Dreyer" in the CCE


def test_measure_writes_nothing(catalogue_db, tmp_path):
    _sides(catalogue_db)
    before = _row_counts(catalogue_db)
    run(catalogue_db, _snapshot(tmp_path))
    assert _row_counts(catalogue_db) == before


def test_render_lists_examples(catalogue_db, tmp_path):
    _sides(catalogue_db)
    md = render(run(catalogue_db, _snapshot(tmp_path)), "QUALITY")
    assert "One Sweet Kiss" in md and "catalogofcopyrig243libr#14110" in md and "QUALITY" in md


def test_sample_limits_sides(catalogue_db, tmp_path):
    _sides(catalogue_db)
    assert run(catalogue_db, _snapshot(tmp_path), sample=2).sides == 2

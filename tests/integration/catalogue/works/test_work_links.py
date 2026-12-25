# Stage B3 on stored sides: mention_work, local works, mention_no_work (rebuild.stage_b_works).

import json

import rebuild.stage_b_works
from rebuild.stage_b_works import BUILD_VERSION
from tests.works_helpers import GND_LINES, gnd_work, import_sides, link_works, mention_id, record

PUCCINI = [("Puccini, Giacomo", "Komponist")]
GRUN = [("Bernhard Grün", "Komponist")]


def links(conn, mid):
    return {(r["work_id"], r["status"], r["method"]) for r in conn.execute(
        "select work_id, status, method from mention_work where mention_id = %s", (mid,))}


def test_side_links_to_gnd_work(catalogue_db, tmp_path):
    conn = catalogue_db
    import_sides(conn, record("a", "O mein teures Väterchen", PUCCINI))
    counts = link_works(conn, tmp_path / "gnd")
    row = conn.execute("select * from mention_work where mention_id = %s", (mention_id(conn, "a"),)).fetchone()
    assert (row["work_id"], row["status"], row["method"]) == (gnd_work(conn, "300122241"), "candidate", "composer_exact")
    assert row["build_version"] == BUILD_VERSION and row["segment"] == "O mein teures Väterchen"
    assert counts["linked"] == 1 and counts["sides"] == 1


def test_both_sides_title_links_both_works_uncertain(catalogue_db, tmp_path):
    conn = catalogue_db
    import_sides(conn, record("a", "Vissi D'arte / O Mio Babbino Caro", PUCCINI))
    link_works(conn, tmp_path / "gnd")
    rows = conn.execute("select work_id, side_uncertain from mention_work where mention_id = %s",
                        (mention_id(conn, "a"),)).fetchall()
    assert {(r["work_id"], r["side_uncertain"]) for r in rows} == {
        (gnd_work(conn, "300122535"), True), (gnd_work(conn, "300122241"), True)}


def test_two_sides_with_one_key_form_a_local_work(catalogue_db, tmp_path):
    conn = catalogue_db
    import_sides(conn, record("a", "Mein kleiner grüner Kaktus", GRUN), record("b", "Mein kleiner grüner Kaktus", GRUN))
    link_works(conn, tmp_path / "gnd")
    work = conn.execute("select * from work where origin = 'local'").fetchone()
    assert (work["work_key"], work["status"], work["composer_key"]) == ("grun|mein kleiner gruner kaktus", "candidate", "grun")
    assert links(conn, mention_id(conn, "a")) == links(conn, mention_id(conn, "b")) == {(work["id"], "candidate", "local")}


def test_non_musical_side_gets_no_work(catalogue_db, tmp_path):
    conn = catalogue_db
    import_sides(conn, record("a", "Rezitation: Der Erlkönig"))
    link_works(conn, tmp_path / "gnd")
    row = conn.execute("select * from mention_no_work where mention_id = %s", (mention_id(conn, "a"),)).fetchone()
    assert row["reason"] == "non_musical"


def test_sides_of_one_key_in_different_batches_form_one_local_work(catalogue_db, tmp_path, monkeypatch):
    conn = catalogue_db
    monkeypatch.setattr(rebuild.stage_b_works, "BATCH", 1)
    import_sides(conn, record("a", "Ein Lied ohne Namen am Rhein"), record("b", "Ein Lied ohne Namen am Rhein"))
    counts = link_works(conn, tmp_path / "gnd")
    assert counts["local_works"] == 1
    work = conn.execute("select id from work where origin = 'local'").fetchone()["id"]
    assert links(conn, mention_id(conn, "a")) == links(conn, mention_id(conn, "b")) == {(work, "candidate", "local")}


def test_side_without_composer_links_by_credited_person(catalogue_db, tmp_path):
    # #121: the composer credited only as accompanist, through a merged person, still links his work.
    conn = catalogue_db
    babbino = next(json.loads(line) for line in GND_LINES if json.loads(line)["gndIdentifier"] == "300122241")
    composer_gnd = babbino["firstComposer"][0]["id"].rsplit("/", 1)[1]
    composer = conn.execute("insert into person (name, gnd) values ('Puccini, Giacomo', %s) returning id",
                            (composer_gnd,)).fetchone()["id"]
    merged = conn.execute("insert into person (name) values ('G. Puccini') returning id").fetchone()["id"]
    conn.execute("insert into person_redirect (old_id, new_id) values (%s, %s)", (merged, composer))
    import_sides(conn, record("a", "O mio babbino caro", [("Giacomo Puccini", "Begleitung")]))
    mid = mention_id(conn, "a")
    conn.execute("update mention_person set person_id = %s where mention_id = %s", (merged, mid))
    conn.commit()
    assert conn.execute("select role_category from mention_person where mention_id = %s",
                        (mid,)).fetchone()["role_category"] not in ("composer", "author", "lyricist", "arranger")
    link_works(conn, tmp_path / "gnd")
    assert links(conn, mid) == {(gnd_work(conn, "300122241"), "candidate", "composer_person")}

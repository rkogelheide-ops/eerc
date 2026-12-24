import json

from catalogue.works import anchors, build
from catalogue.works.__main__ import main
from catalogue.works.duplicates import load_anchors, plan_merges
from tests.works_helpers import gnd_work, import_sides, record, write_snapshot

LEONCAVALLO = {"id": "https://d-nb.info/gnd/118596942", "label": "Leoncavallo, Ruggero"}


def line(gnd, name, parent=None):
    rec = {"type": ["Work", "AuthorityResource", "MusicalWork"], "gndIdentifier": gnd, "preferredName": name,
           "firstComposer": [LEONCAVALLO], "formOfWorkAndExpression": [{"id": "x", "label": "Arie"}]}
    if parent:
        rec["broaderTermPartitive"] = [{"id": f"https://d-nb.info/gnd/{parent}", "label": "Pagliacci"}]
    return json.dumps(rec)


def resolved(conn, work_id):
    row = conn.execute("select new_id from work_redirect where old_id = %s", (work_id,)).fetchone()
    return row["new_id"] if row else work_id


def test_merge_duplicates_moves_links_and_keeps_parent(catalogue_db, tmp_path):
    conn = catalogue_db
    lines = [line("900001", "Pagliacci"),
             line("900002", "Pagliacci. Vesti la giubba", parent="900001"),
             line("900003", "Pagliacci. Vesti la giubba", parent="900001")]
    anchors.run(conn, write_snapshot(tmp_path / "gnd", lines))
    a, b = gnd_work(conn, "900002"), gnd_work(conn, "900003")
    pagliacci = gnd_work(conn, "900001")
    # the plan finds the pair; the keeper is the lower GND id (equal title counts)
    assert plan_merges(load_anchors(conn)) == [(a, b)]
    # one side is linked to each work before the merge
    import_sides(conn, record("s1", "Vesti la giubba", [("Leoncavallo, Ruggero", "Komponist")]),
                 record("s2", "Vesti la giubba", [("Leoncavallo, Ruggero", "Komponist")]))
    sides = [r["id"] for r in conn.execute("select id from mention")]
    conn.execute("insert into mention_work (mention_id, work_id, status, method, build_version)"
                 " values (%s, %s, 'candidate', 'test', 'x'), (%s, %s, 'candidate', 'test', 'x')",
                 (sides[0], a, sides[1], b))
    conn.commit()
    assert main(["merge-duplicates", "--dry-run"]) == 0
    conn.rollback()
    assert conn.execute("select count(*) n from work_redirect").fetchone()["n"] == 0
    assert main(["merge-duplicates"]) == 0
    assert main(["merge-duplicates"]) == 0      # idempotent
    conn.rollback()
    assert resolved(conn, b) == a
    assert {w for (w,) in ((r["work_id"],) for r in conn.execute(
        "select work_id from mention_work where mention_id = any(%s)", (sides,)))} == {a}
    build.build_works(conn)
    conn.rollback()
    parent = conn.execute("select to_work_id from work_relation where from_work_id = %s and type = 'part_of'",
                          (a,)).fetchone()["to_work_id"]
    assert parent == pagliacci
    assert conn.execute("select count(*) n from work_redirect").fetchone()["n"] == 1


def test_second_run_merges_children_of_parents_merged_before(catalogue_db, tmp_path):
    """An incremental run after an earlier merge resolves parents through work_redirect, as B3
    does in one go (#208): children of the two merged parents merge too."""
    conn = catalogue_db
    first = [line("900001", "Pagliacci"), line("900004", "Pagliacci"),
             line("900005", "Pagliacci. Vesti la giubba", parent="900004")]
    anchors.run(conn, write_snapshot(tmp_path / "gnd1", first))
    assert main(["merge-duplicates"]) == 0
    conn.rollback()
    kept, merged = gnd_work(conn, "900001"), gnd_work(conn, "900004")
    assert resolved(conn, merged) == kept
    # a later load brings a second "Vesti la giubba", under the parent that was kept
    anchors.run(conn, write_snapshot(tmp_path / "gnd2", first + [line("900003", "Pagliacci. Vesti la giubba",
                                                                     parent="900001")]))
    assert main(["merge-duplicates"]) == 0
    conn.rollback()
    assert resolved(conn, gnd_work(conn, "900005")) == resolved(conn, gnd_work(conn, "900003"))


def test_rule_left_out_merges_nothing(catalogue_db, tmp_path):
    anchors.run(catalogue_db, write_snapshot(tmp_path / "gnd", [line("900002", "Mattinata"), line("900003", "Mattinata")]))
    assert main(["merge-duplicates", "--without", "duplicates"]) == 0
    catalogue_db.rollback()
    assert catalogue_db.execute("select count(*) n from work_redirect").fetchone()["n"] == 0

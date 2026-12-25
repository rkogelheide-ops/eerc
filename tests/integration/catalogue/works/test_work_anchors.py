# Loading GND works into the work tables (catalogue.works.anchors).

from catalogue.works import anchors, snapshot
from tests.works_helpers import write_snapshot


def work_id(conn, gnd_id):
    return conn.execute("select id from work where gnd = %s", (gnd_id,)).fetchone()["id"]


def parent_of(conn, wid):
    row = conn.execute("select to_work_id from work_relation where from_work_id = %s and type = 'part_of'",
                       (wid,)).fetchone()
    return row and row["to_work_id"]


def test_load_gnd_fixture_builds_tree(catalogue_db, tmp_path):
    anchors.load(catalogue_db, snapshot.read_gnd(write_snapshot(tmp_path)))
    babbino, schicchi, trittico = (work_id(catalogue_db, g) for g in ("300122241", "300122233", "300234775"))
    assert parent_of(catalogue_db, babbino) == schicchi        # broaderTermPartitive
    assert parent_of(catalogue_db, schicchi) == trittico       # name prefix "Il trittico"
    w = catalogue_db.execute("select * from work where id = %s", (babbino,)).fetchone()
    assert (w["title"], w["origin"], w["status"], w["composer_key"]) == ("O mio babbino caro", "gnd", "authority", "puccini")
    assert w["composer_text"] == "Puccini, Giacomo" and w["work_type"] == "aria"
    titles = {r["normalized"] for r in catalogue_db.execute("select normalized from work_title where work_id = %s", (babbino,))}
    assert {"o mein teures vaterchen", "o mio babbino caro"} <= titles
    assert catalogue_db.execute("select count(*) n from work where gnd = '4128140-8'").fetchone()["n"] == 0


def test_composer_linked_when_person_exists(catalogue_db, tmp_path):
    person = catalogue_db.execute("insert into person (name, gnd) values ('Puccini, Giacomo', '118596942')"
                                  " returning id").fetchone()["id"]
    catalogue_db.commit()
    stats = anchors.load(catalogue_db, snapshot.read_gnd(write_snapshot(tmp_path)))
    w = catalogue_db.execute("select composer_person_id from work where gnd = '300122241'").fetchone()
    assert w["composer_person_id"] == person and stats.persons_linked == 5   # five Puccini works

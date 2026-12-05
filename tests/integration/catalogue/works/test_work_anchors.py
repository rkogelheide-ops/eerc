# Loading GND works into the work tables (catalogue.works.anchors).

import gzip
import json

import pytest

from catalogue.works import anchors, snapshot
from tests.catalogue_helpers import FIXTURES

LINES = (FIXTURES / "works" / "gnd_works.jsonl").read_text(encoding="utf-8").splitlines()


def write_snapshot(folder, lines=LINES, marker=True):
    folder.mkdir(parents=True, exist_ok=True)
    with gzip.open(folder / snapshot.SNAPSHOT_FILE, "wt", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    if marker:
        (folder / snapshot.MARKER_FILE).write_text(json.dumps({"records": len(lines), "fetched": "2026-12-05"}))
    return folder / snapshot.SNAPSHOT_FILE


def work_id(conn, gnd_id):
    return conn.execute("select id from work where gnd = %s", (gnd_id,)).fetchone()["id"]


def parent_of(conn, wid):
    row = conn.execute("select to_work_id from work_relation where from_work_id = %s and type = 'part_of'",
                       (wid,)).fetchone()
    return row and row["to_work_id"]


def test_load_gnd_fixture_builds_tree(catalogue_db, tmp_path):
    anchors.run(catalogue_db, write_snapshot(tmp_path))
    babbino, schicchi, trittico = (work_id(catalogue_db, g) for g in ("300122241", "300122233", "300234775"))
    assert parent_of(catalogue_db, babbino) == schicchi        # broaderTermPartitive
    assert parent_of(catalogue_db, schicchi) == trittico       # name prefix "Il trittico"
    w = catalogue_db.execute("select * from work where id = %s", (babbino,)).fetchone()
    assert (w["title"], w["origin"], w["status"], w["composer_key"]) == ("O mio babbino caro", "gnd", "authority", "puccini")
    assert w["composer_text"] == "Puccini, Giacomo" and w["work_type"] == "aria"
    titles = {r["normalized"] for r in catalogue_db.execute("select normalized from work_title where work_id = %s", (babbino,))}
    assert {"o mein teures vaterchen", "o mio babbino caro"} <= titles
    assert catalogue_db.execute("select count(*) n from work where gnd = '4128140-8'").fetchone()["n"] == 0


def test_load_is_idempotent(catalogue_db, tmp_path):
    path = write_snapshot(tmp_path)
    first = anchors.run(catalogue_db, path)
    assert first.works_written == 10 and first.relations_written > 0
    again = anchors.run(catalogue_db, path)
    assert again == anchors.LoadStats(0, 0, 0, 0)


def test_changed_record_updates_only_that_work(catalogue_db, tmp_path):
    anchors.run(catalogue_db, write_snapshot(tmp_path / "a"))
    changed = [json.loads(line) for line in LINES]
    for record in changed:
        if record["gndIdentifier"] == "300300131":
            record["variantName"].append("Die Post (Posthorn)")
    stats = anchors.run(catalogue_db, write_snapshot(tmp_path / "b", [json.dumps(r, ensure_ascii=False) for r in changed]))
    assert stats.works_written == 1 and stats.titles_written == 1


def test_composer_linked_when_person_exists(catalogue_db, tmp_path):
    person = catalogue_db.execute("insert into person (name, gnd) values ('Puccini, Giacomo', '118596942')"
                                  " returning id").fetchone()["id"]
    catalogue_db.commit()
    stats = anchors.run(catalogue_db, write_snapshot(tmp_path))
    w = catalogue_db.execute("select composer_person_id from work where gnd = '300122241'").fetchone()
    assert w["composer_person_id"] == person and stats.persons_linked == 5   # five Puccini works


def test_load_refuses_incomplete_snapshot(catalogue_db, tmp_path):
    with pytest.raises(snapshot.SnapshotMissing):
        anchors.run(catalogue_db, write_snapshot(tmp_path, marker=False))
    assert catalogue_db.execute("select count(*) n from work").fetchone()["n"] == 0


def test_load_records_maintenance_run(catalogue_db, tmp_path):
    anchors.run(catalogue_db, write_snapshot(tmp_path))
    run = catalogue_db.execute("select * from import_run order by id desc limit 1").fetchone()
    assert run["source_id"] is None and run["status"] == "done" and "load-works" in run["note"]

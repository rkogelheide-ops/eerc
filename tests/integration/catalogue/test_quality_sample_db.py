# Quality sample (#261): the draw and the review rows of a sampled recording, against the database.

from catalogue.importers.flow import run_import
from catalogue.quality_sample.draw import draw, read_sample, write_sample
from tests.integration.catalogue.test_recording_evidence_db import (
    Holding, credit, rec, recording_of, work_link,
)


def fixture(conn):
    run_import(conn, Holding, [rec("a", "Victor", "A 100", "Ave Maria"), rec("b", "Victor", "A 200", "Celeste Aida"),
                               rec("c", "Odeon", "xB 300", "Mattinata")], complete=True)
    p = conn.execute("insert into person (name, birth_text) values ('Caruso, Enrico', '1873')"
                     " returning id").fetchone()["id"]
    w = conn.execute("insert into work (title, origin, status) values ('Ave Maria', 'local', 'candidate')"
                     " returning id").fetchone()["id"]
    credit(conn, "a", p, "authority", role="vocal")
    work_link(conn, "a", w)
    conn.commit()
    return p, w


def test_draw_takes_every_recording_once_and_is_reproducible(catalogue_db):
    fixture(catalogue_db)
    rows = draw(catalogue_db, size=10, batches=2, seed="s")
    ids = {recording_of(catalogue_db, k) for k in "abc"}
    assert {r["recording_id"] for r in rows} == ids
    assert [r["rank"] for r in rows] == [1, 2, 3] and [r["batch"] for r in rows] == [1, 1, 2]
    assert {r["era"] for r in rows} == {"undated"} and {r["source"] for r in rows} == {"dnb"}
    assert draw(catalogue_db, size=10, batches=2, seed="s") == rows
    assert len(draw(catalogue_db, size=2, batches=1, seed="s")) == 2


def test_sample_file_round_trips(tmp_path, catalogue_db):
    fixture(catalogue_db)
    rows = draw(catalogue_db, size=10, batches=2, seed="s")
    write_sample(tmp_path / "s.json", rows)
    assert read_sample(tmp_path / "s.json") == rows

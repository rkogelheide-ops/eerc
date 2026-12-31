# Quality sample (#261): the draw and the review rows of a sampled recording, against the database.

from tests.rebuild_helpers import load_records
from catalogue.quality_sample.draw import draw, read_sample, write_sample
from catalogue.quality_sample.rows import WHY, review
from catalogue.works.recording_works import MOVED_METHODS
from tests.integration.catalogue.test_recording_evidence_db import (
    Holding, credit, rec, recording_of, work_link,
)


def fixture(conn):
    load_records(conn, {"dnb": [rec("a", "Victor", "A 100", "Ave Maria"), rec("b", "Victor", "A 200", "Celeste Aida"),
                               rec("c", "Odeon", "xB 300", "Mattinata")]}, importers={"dnb": Holding})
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


def test_review_rows_cover_entries_titles_and_every_credit(catalogue_db):
    p, w = fixture(catalogue_db)                      # Caruso linked on "a", work "Ave Maria"
    credit(catalogue_db, "a", None, None, name="Bruno Balz", role="lyricist", position=2)   # unlinked credit
    q = catalogue_db.execute("insert into person (name) values ('Balz, Bruno') returning id").fetchone()["id"]
    catalogue_db.commit()
    r = review(catalogue_db, recording_of(catalogue_db, "a"))
    kinds = [row.kind for row in r.rows]
    assert kinds.count("entry") == 1 and kinds.count("work") == 1 and kinds.count("person") == 2
    assert [row.label for row in r.rows] == ["E1", "W1", "P1", "P2"]
    work = next(x for x in r.rows if x.kind == "work")
    assert work.linked_id == w and work.why == WHY["local"]
    balz = next(x for x in r.rows if x.text == "Bruno Balz")
    assert balz.linked_id is None and [c.id for c in balz.candidates] == [q]
    caruso = next(x for x in r.rows if x.kind == "person" and x.linked_id == p)
    assert caruso.shown_as.startswith("Vocal")      # site label, not "vocal"
    assert "Enrico Caruso" in caruso.shown_as        # name as the page shows it
    assert all("$" in x.where or "·" in x.where for x in r.rows)
    assert [rec.source_code for rec in r.records] == ["dnb"]
    marks = {s.mark for line in r.records[0].lines for s in line if s.mark}
    assert {"E1", "W1"} <= marks                     # matrix and title found in the raw record


def test_unlinked_title_lists_works_of_that_title(catalogue_db):
    fixture(catalogue_db)
    other = catalogue_db.execute("insert into work (title, origin, status) values ('Mattinata', 'gnd', 'candidate')"
                                 " returning id").fetchone()["id"]
    catalogue_db.execute("insert into work_title (work_id, title, normalized, kind, source)"
                         " values (%s, 'Mattinata', 'mattinata', 'preferred', 'gnd')", (other,))
    catalogue_db.commit()
    r = review(catalogue_db, recording_of(catalogue_db, "c"))
    work = next(x for x in r.rows if x.kind == "work")
    assert work.linked_id is None and work.text == "Mattinata" and [c.id for c in work.candidates] == [other]
    assert work.key.endswith("|Mattinata|-")


def test_review_follows_a_merge(catalogue_db):
    fixture(catalogue_db)
    a = recording_of(catalogue_db, "a")
    catalogue_db.execute("insert into recording_redirect (old_id, new_id) values (%s, %s)", (a + 1000, a))
    assert review(catalogue_db, a + 1000).recording_id == a
    assert review(catalogue_db, a + 2000) is None


def test_title_with_subtitle_is_marked_by_its_main_title(catalogue_db):
    from catalogue.importers.model import SourceRecord
    payload = {"mentions": [{"matrix_raw": "A 400", "label": "Victor", "catalog_no": None,
                             "title": "Mattinata : Lied", "date_text": None, "year_from": None, "year_to": None,
                             "catalog_url": None}],
               "df": [["245", "1", "0", [["a", "Mattinata"], ["b", "Lied"]]]]}
    load_records(catalogue_db, {"dnb": [SourceRecord("m", payload)]}, importers={"dnb": Holding})
    r = review(catalogue_db, recording_of(catalogue_db, "m"))
    work = next(x for x in r.rows if x.kind == "work")
    assert work.where.endswith("· 245 $a")


def test_two_credits_of_one_name_get_their_own_keys(catalogue_db):
    # "Text und Musik: Fritz Weber" gives a composer and a lyricist credit with the same text.
    fixture(catalogue_db)
    credit(catalogue_db, "b", None, None, name="Fritz Weber", role="composer", position=1)
    credit(catalogue_db, "b", None, None, name="Fritz Weber", role="lyricist", position=2)
    credit(catalogue_db, "b", None, None, name="Fritz Weber", role="lyricist", position=3)
    catalogue_db.commit()
    rows = [x for x in review(catalogue_db, recording_of(catalogue_db, "b")).rows if x.kind == "person"]
    assert len(rows) == 3 and len({x.key for x in rows}) == 3


def test_every_moved_link_is_explained():
    assert set(MOVED_METHODS) <= set(WHY)

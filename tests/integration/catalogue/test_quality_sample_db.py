# Catalogue-wide quality sample (#261): draw, export and a rerun against the database.

from catalogue.importers.flow import run_import
from catalogue.quality_sample import draw, export, score
from tests.integration.catalogue.test_recording_evidence_db import (
    Holding, credit, mention_of, rec, recording_of, work_link,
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


def sample_rows(conn, **kwargs):
    # As read back from the sample CSV: strings.
    return [{k: str(v) for k, v in row.items()} for row in draw(conn, **kwargs)]


def test_draw_takes_every_recording_once_and_is_reproducible(catalogue_db):
    fixture(catalogue_db)
    rows = draw(catalogue_db, size=10, batches=2, seed="s")
    ids = {recording_of(catalogue_db, k) for k in "abc"}
    assert {r["recording_id"] for r in rows} == ids
    assert [r["rank"] for r in rows] == [1, 2, 3] and [r["batch"] for r in rows] == [1, 1, 2]
    assert {r["era"] for r in rows} == {"undated"} and {r["source"] for r in rows} == {"dnb"}
    assert draw(catalogue_db, size=10, batches=2, seed="s") == rows
    assert len(draw(catalogue_db, size=2, batches=1, seed="s")) == 2


def test_export_lists_entries_persons_and_works(catalogue_db):
    p, w = fixture(catalogue_db)
    sample = sample_rows(catalogue_db, size=10, batches=1, seed="s")
    lines = export(catalogue_db, sample, "http://x")
    a = str(recording_of(catalogue_db, "a"))
    mine = {(l["kind"], l["key"]) for l in lines if str(l["recording_id"]) == a}
    assert mine == {("entry", "dnb|a|A 100"), ("person", f"{p}|vocal"), ("work", str(w))}
    person = next(l for l in lines if l["kind"] == "person")
    assert person["item"] == "Caruso, Enrico (1873–) as vocal" and person["link"] == f"http://x/person/{p}"
    assert {l["status"] for l in lines} == {""} and {l["verdict"] for l in lines} == {""}


def test_export_says_why_a_work_is_linked(catalogue_db):
    p, w = fixture(catalogue_db)
    v = catalogue_db.execute("insert into work (title, origin, status, gnd) values ('Ave Maria (Schubert)', 'gnd',"
                             " 'authority', '300000001') returning id").fetchone()["id"]
    work_link(catalogue_db, "a", v)
    catalogue_db.execute("update mention_work set segment = 'Ave Maria'")
    catalogue_db.commit()
    lines = export(catalogue_db, sample_rows(catalogue_db, size=10, batches=1, seed="s"), "http://x")
    detail = {l["key"]: l["detail"] for l in lines if l["kind"] == "work"}
    assert detail[str(v)] == "found by 'Ave Maria' (test); GND 300000001; the same title also gave: Ave Maria"
    assert detail[str(w)] == "found by 'Ave Maria' (test); the same title also gave: Ave Maria (Schubert)"


def test_rerun_keeps_verdicts_reports_fixed_and_new(catalogue_db):
    p, w = fixture(catalogue_db)
    sample = sample_rows(catalogue_db, size=10, batches=1, seed="s")
    checked = [{**l, "recording_id": str(l["recording_id"]),
                "verdict": "wrong" if l["kind"] == "work" else "ok"} for l in export(catalogue_db, sample, "http://x")]

    # Next build: the wrong work link is gone, a new performer is linked.
    catalogue_db.execute("delete from mention_work")
    q = catalogue_db.execute("insert into person (name) values ('Tetrazzini, Luisa') returning id").fetchone()["id"]
    credit(catalogue_db, "b", q, "authority", role="vocal")
    catalogue_db.commit()

    lines = export(catalogue_db, sample, "http://x", previous=checked)
    status = {(l["kind"], l["key"]): (l["status"], l["verdict"]) for l in lines}
    assert status[("work", str(w))] == ("gone", "wrong")
    assert status[("person", f"{q}|vocal")] == ("new", "")
    assert status[("person", f"{p}|vocal")] == ("same", "ok")
    result = score([{k: str(v) for k, v in l.items()} for l in lines])
    assert [l["key"] for l in result["fixed"]] == [str(w)]
    assert [l["key"] for l in result["to_check"]] == [f"{q}|vocal"]


def test_rerun_follows_a_merged_recording(catalogue_db):
    fixture(catalogue_db)
    sample = sample_rows(catalogue_db, size=10, batches=1, seed="s")
    a, c = recording_of(catalogue_db, "a"), recording_of(catalogue_db, "c")
    catalogue_db.execute("update mention set recording_id = %s where id = %s", (a, mention_of(catalogue_db, "c")))
    catalogue_db.execute("insert into recording_redirect (old_id, new_id) values (%s, %s)", (c, a))
    catalogue_db.commit()
    lines = export(catalogue_db, sample, "http://x", previous=[])
    for_c = [l for l in lines if l["recording_id"] == c]
    assert for_c and all(f"now recording {a}" in l["note"] for l in for_c)


def test_disc_item_lists_label_number_and_title_per_record(catalogue_db):
    fixture(catalogue_db)
    # Records a and b on one disc (two sides); c stays on a disc of its own and is not listed.
    catalogue_db.execute("update source_record set disc_id = (select disc_id from source_record where external_id = 'a')"
                         " where external_id = 'b'")
    catalogue_db.execute("update mention set catalog_no = '5000'")
    catalogue_db.commit()
    lines = export(catalogue_db, sample_rows(catalogue_db, size=10, batches=1, seed="s"), "http://x")
    discs = {(l["recording_id"], l["item"], l["detail"]) for l in lines if l["kind"] == "disc"}
    assert {(rid, item) for rid, item, _ in discs} == {
        (recording_of(catalogue_db, k), next(iter(discs))[1]) for k in "ab"}
    item, detail = next(iter(discs))[1:]
    assert item.endswith(": Victor 5000, 2 records")
    assert detail == "dnb a: Victor 5000 · Ave Maria\ndnb b: Victor 5000 · Celeste Aida"

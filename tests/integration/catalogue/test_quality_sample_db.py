# Catalogue-wide quality sample (#261): draw, export and a rerun against the database.

import json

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


def data(line):
    return json.loads(line["data"])


def test_export_lists_entries_persons_and_works(catalogue_db):
    p, w = fixture(catalogue_db)
    sample = sample_rows(catalogue_db, size=10, batches=1, seed="s")
    lines = export(catalogue_db, sample, "http://x")
    a = recording_of(catalogue_db, "a")
    mine = [(l["kind"], l["key"]) for l in lines if l["recording_id"] == a]
    assert mine == [("recording", ""), ("entry", "dnb|a|A 100"), ("work", str(w)), ("person", str(p))]
    person = next(l for l in lines if l["kind"] == "person")
    assert person["label"] == "Enrico Caruso (1873–) · Vocal" and person["link"] == f"http://x/person/{p}"
    assert data(person) == {"name": "Enrico Caruso", "life": "1873–", "roles": ["Vocal"], "ids": {},
                            "credits": [{"name": "Caruso", "role": "", "source": "Deutsche Nationalbibliothek", "n": 1}]}
    entry = next(l for l in lines if l["kind"] == "entry" and l["recording_id"] == a)
    assert data(entry)["matrix"] == "A 100" and data(entry)["title"] == "Ave Maria"
    assert {l["status"] for l in lines} == {""} and {l["verdict"] for l in lines} == {""}


def test_one_person_line_with_all_roles_and_unlinked_credits_as_context(catalogue_db):
    p, _ = fixture(catalogue_db)
    credit(catalogue_db, "a", p, "authority", role="composer", position=2)
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, role, role_category)"
                         " values (%s, 3, 'Axel Mahrberg', 'Text', 'lyricist')", (mention_of(catalogue_db, "a"),))
    catalogue_db.commit()
    lines = export(catalogue_db, sample_rows(catalogue_db, size=10, batches=1, seed="s"), "http://x")
    a = recording_of(catalogue_db, "a")
    [person] = [l for l in lines if l["kind"] == "person"]
    assert data(person)["roles"] == ["Vocal", "Composition"]
    [info] = [l for l in lines if l["kind"] == "recording" and l["recording_id"] == a]
    assert data(info)["unlinked"] == [{"name": "Axel Mahrberg", "role": "Text",
                                       "source": "Deutsche Nationalbibliothek", "n": 1}]


def test_export_says_why_a_work_is_linked(catalogue_db):
    p, w = fixture(catalogue_db)
    v = catalogue_db.execute("insert into work (title, origin, status, gnd) values ('Ave Maria (Schubert)', 'gnd',"
                             " 'authority', '300000001') returning id").fetchone()["id"]
    work_link(catalogue_db, "a", v)
    catalogue_db.execute("update mention_work set segment = 'Ave Maria', method = 'composer_exact'")
    catalogue_db.commit()
    lines = export(catalogue_db, sample_rows(catalogue_db, size=10, batches=1, seed="s"), "http://x")
    works = {l["key"]: data(l) for l in lines if l["kind"] == "work"}
    assert works[str(v)] == {"title": "Ave Maria (Schubert)", "composer": "", "gnd": "300000001", "authority": True,
                             "source_titles": ["Ave Maria"], "how": ["title and composer match"],
                             "also": ["Ave Maria"], "notes": []}
    assert works[str(w)]["also"] == ["Ave Maria (Schubert)"] and works[str(w)]["authority"] is False


def test_rerun_keeps_verdicts_reports_fixed_and_new(catalogue_db):
    p, w = fixture(catalogue_db)
    sample = sample_rows(catalogue_db, size=10, batches=1, seed="s")
    checked = [{**l, "recording_id": str(l["recording_id"]),
                "verdict": "wrong" if l["kind"] == "work" else "ok" if l["kind"] != "recording" else "",
                "reason": "other_piece" if l["kind"] == "work" else ""}
               for l in export(catalogue_db, sample, "http://x")]

    # Next build: the wrong work link is gone, a new performer is linked.
    catalogue_db.execute("delete from mention_work")
    q = catalogue_db.execute("insert into person (name) values ('Tetrazzini, Luisa') returning id").fetchone()["id"]
    credit(catalogue_db, "b", q, "authority", role="vocal")
    catalogue_db.commit()

    lines = export(catalogue_db, sample, "http://x", previous=checked)
    status = {(l["kind"], l["key"]): (l["status"], l["verdict"]) for l in lines if l["kind"] != "recording"}
    assert status[("work", str(w))] == ("gone", "wrong")
    assert status[("person", str(q))] == ("new", "")
    assert status[("person", str(p))] == ("same", "ok")
    result = score([{k: str(v) for k, v in l.items()} for l in lines])
    assert [l["key"] for l in result["fixed"]] == [str(w)]
    assert [l["key"] for l in result["to_check"]] == [str(q)]


def test_rerun_follows_a_merged_recording(catalogue_db):
    fixture(catalogue_db)
    sample = sample_rows(catalogue_db, size=10, batches=1, seed="s")
    a, c = recording_of(catalogue_db, "a"), recording_of(catalogue_db, "c")
    catalogue_db.execute("update mention set recording_id = %s where id = %s", (a, mention_of(catalogue_db, "c")))
    catalogue_db.execute("insert into recording_redirect (old_id, new_id) values (%s, %s)", (c, a))
    catalogue_db.commit()
    lines = export(catalogue_db, sample, "http://x", previous=[])
    [info] = [l for l in lines if l["recording_id"] == c and l["kind"] == "recording"]
    assert info["note"] == f"now recording {a}"


def test_disc_item_lists_label_number_and_title_per_record(catalogue_db):
    fixture(catalogue_db)
    # Records a and b on one disc (two sides); c stays on a disc of its own and is not listed.
    catalogue_db.execute("update source_record set disc_id = (select disc_id from source_record where external_id = 'a')"
                         " where external_id = 'b'")
    catalogue_db.execute("update mention set catalog_no = '5000'")
    catalogue_db.commit()
    lines = export(catalogue_db, sample_rows(catalogue_db, size=10, batches=1, seed="s"), "http://x")
    discs = [l for l in lines if l["kind"] == "disc"]
    assert sorted(l["recording_id"] for l in discs) == sorted(recording_of(catalogue_db, k) for k in "ab")
    assert discs[0]["label"].endswith(": Victor 5000, 2 records")
    assert [(r["id"], r["label"], r["number"], r["title"]) for r in data(discs[0])["records"]] == [
        ("a", "Victor", "5000", "Ave Maria"), ("b", "Victor", "5000", "Celeste Aida")]


def test_rerun_rechecks_items_whose_shown_name_or_roles_changed(catalogue_db):
    p, w = fixture(catalogue_db)
    sample = sample_rows(catalogue_db, size=10, batches=1, seed="s")
    checked = [{**l, "recording_id": str(l["recording_id"]),
                "verdict": "wrong" if l["kind"] == "person" else "ok" if l["kind"] != "recording" else "",
                "reason": "wrong_name" if l["kind"] == "person" else "",
                "note": "kept" if l["kind"] == "work" else ""}
               for l in export(catalogue_db, sample, "http://x")]

    # Next build: the person's name is fixed; the work is unchanged.
    catalogue_db.execute("update person set name = 'Caruso, Enrico (tenor)' where id = %s", (p,))
    catalogue_db.commit()
    lines = export(catalogue_db, sample, "http://x", previous=checked)
    [person] = [l for l in lines if l["kind"] == "person"]
    assert (person["status"], person["verdict"], person["reason"]) == ("changed", "", "")
    assert person["note"] == "before: Enrico Caruso (1873–) · Vocal [wrong: wrong_name]"
    [work] = [l for l in lines if l["kind"] == "work"]
    assert (work["status"], work["verdict"], work["note"]) == ("same", "ok", "kept")


def test_person_roles_are_the_labels_the_recording_page_shows(catalogue_db):
    p, _ = fixture(catalogue_db)
    catalogue_db.execute("update mention_person set role = 'Bariton', role_term = 'baritone'")
    catalogue_db.commit()
    lines = export(catalogue_db, sample_rows(catalogue_db, size=10, batches=1, seed="s"), "http://x")
    [person] = [l for l in lines if l["kind"] == "person"]
    assert data(person)["roles"] == ["Baritone"]
    assert data(person)["credits"][0]["role"] == "Bariton"


def test_rerun_keeps_an_unchecked_line_open_without_marking_it_changed(catalogue_db):
    p, _ = fixture(catalogue_db)
    sample = sample_rows(catalogue_db, size=10, batches=1, seed="s")
    unchecked = [{**l, "recording_id": str(l["recording_id"])} for l in export(catalogue_db, sample, "http://x")]
    catalogue_db.execute("update person set name = 'Caruso, Enrico (tenor)' where id = %s", (p,))
    catalogue_db.commit()
    [person] = [l for l in export(catalogue_db, sample, "http://x", previous=unchecked) if l["kind"] == "person"]
    assert (person["status"], person["verdict"], person["note"]) == ("same", "", "")

# Read-only report of person duplicate merges (#62): merges, blocked pairs and the owner's sample.

import csv

from tests.rebuild_helpers import load_records
from catalogue.person_duplicates import write_report
from tests.integration.catalogue.test_recording_evidence_db import Holding, credit, rec


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def person(conn, name, **ids):
    cols = ["name"] + list(ids)
    return conn.execute(f"insert into person ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})"
                        " returning id", [name, *ids.values()]).fetchone()["id"]


def test_report_files(catalogue_db, tmp_path):
    load_records(catalogue_db, {"dnb": [rec("r1", "Victor", "B 100", "Deep River")]}, importers={"dnb": Holding})
    keep = person(catalogue_db, "Rose, Fred", gnd="1", name_source="gnd", birth_text="1897-08-24")
    drop = person(catalogue_db, "Fred Rose", discogs="9")
    person(catalogue_db, "Hasse, Hans", gnd="2", name_source="gnd", discogs="1")
    blocked = person(catalogue_db, "Hans Hasse", discogs="2")
    credit(catalogue_db, "r1", drop, "authority")
    catalogue_db.commit()
    before = catalogue_db.execute("select * from person order by id").fetchall()

    from catalogue.authorities.store import AuthorityStore
    counts = write_report(catalogue_db, tmp_path / "out", AuthorityStore(tmp_path / "store"))

    merges = read(tmp_path / "out" / "merges.csv")
    assert [(r["kind"], r["drop_id"], r["keep_id"]) for r in merges] == [("discogs", str(drop), str(keep))]
    assert "Deep River" in merges[0]["drop_titles"]
    assert merges[0]["drop_ids"] == "discogs:9" and merges[0]["keep_ids"] == "gnd:1"
    assert merges[0]["drop_credits"] == "1" and merges[0]["keep_life"].startswith("1897-08-24")
    rows = read(tmp_path / "out" / "blocked.csv")
    assert [(r["drop_id"], r["outcome"]) for r in rows] == [(str(blocked), "anchor_conflict")]
    assert len(read(tmp_path / "out" / "sample.csv")) == 1
    assert counts["merge"] == 1 and counts["anchor_conflict"] == 1
    assert catalogue_db.execute("select * from person order by id").fetchall() == before

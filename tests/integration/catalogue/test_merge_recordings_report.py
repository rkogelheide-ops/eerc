# Read-only report for the evidence merge of recordings (issue #104 part a): weak pairs,
# a sample of strong pairs, and keys whose mentions conflict.

import csv

from catalogue.merge_recordings_report import write_report
from tests.rebuild_helpers import load_records
from tests.integration.catalogue.test_recording_evidence_db import (
    Holding, credit, mention_of, rec, recording_of,
)


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def fixture(conn):
    """A strong pair (A 8346), a weak pair (A 100) and a conflicting key (B 500)."""
    load_records(conn, {"dnb": [
        rec("sv", "Victor", "A 8346", "E lucevan le stelle"), rec("sh", "HMV", "A 8346", "Tosca: E lucevan le stelle"),
        rec("wv", "Victor", "A 100", "Ave Maria"), rec("wh", "HMV", "A 100", "Ave Maria"),
        rec("cv", "Victor", "B 500", "Zigeunerlieder"), rec("ch", "HMV", "B 500", "Mazurka in A minor"),
    ]}, importers={"dnb": Holding})
    p = conn.execute("insert into person (name) values ('Caruso, Enrico') returning id").fetchone()["id"]
    credit(conn, "sv", p, "authority", role="vocal")
    credit(conn, "sh", p, "unique_name")
    # Two labels end up on one recording row without any evidence between them.
    conn.execute("update mention set recording_id = %s where id = %s",
                 (recording_of(conn, "cv"), mention_of(conn, "ch")))
    conn.commit()
    return {k: recording_of(conn, k) for k in ("sv", "sh", "wv", "wh", "cv")}


def test_report_files(catalogue_db, tmp_path):
    fixture(catalogue_db)
    result = write_report(catalogue_db, tmp_path, sample=10)

    weak = read(tmp_path / "weak_pairs.csv")
    assert len(weak) == 1
    assert weak[0]["key_a"].endswith("|A|100|") and weak[0]["key_b"].endswith("|A|100|")
    assert float(weak[0]["title"]) == 1.0 and weak[0]["performer"] == "False"
    assert weak[0]["reason"]

    strong = read(tmp_path / "strong_sample.csv")
    assert {r["key"].split("|", 1)[1] for r in strong} == {"A|8346|"}
    assert {r["source"] for r in strong} == {"dnb"}
    assert {r["label"] for r in strong} == {"Victor", "HMV"}
    assert any("Caruso" in r["performers"] for r in strong)

    conflicts = read(tmp_path / "conflicting_keys.csv")
    assert [r["key"].split("|", 1)[1] for r in conflicts] == ["B|500|"]
    assert conflicts[0]["mentions"] == "2"
    assert "victor" in conflicts[0]["label_groups"] and "hmv" in conflicts[0]["label_groups"]
    assert result == {"weak_pairs": 1, "strong_pairs": 1, "strong_sampled": 1, "conflicting_keys": 1}


def test_sample_size_and_nothing_written(catalogue_db, tmp_path):
    fixture(catalogue_db)
    before = catalogue_db.execute("select id, recording_id, own_recording_id from mention order by id").fetchall()
    write_report(catalogue_db, tmp_path, sample=0)
    assert read(tmp_path / "strong_sample.csv") == []
    assert catalogue_db.execute("select id, recording_id, own_recording_id from mention order by id").fetchall() == before
    assert catalogue_db.execute("select count(*) n from recording_link").fetchone()["n"] == 0

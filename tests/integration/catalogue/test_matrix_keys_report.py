# Read-only report of the matrix key change (issue #104): what the new rules would do.

import csv

from catalogue.matrix_keys_report import write_report
from tests.catalogue_web_data import add_statement


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def old_victor_pair(conn):
    """Two Victor spellings on old text-scoped keys: the registry joins them."""
    add_statement(conn, external_id="v1", matrix_raw="EV 87044", label="Victor (LC 0038)",
                  recording_key='generic:victor (lc 0038)|EV|87044|', catalog_no="87044", title="E lucevan le stelle")
    add_statement(conn, external_id="v2", source="discogs", matrix_raw="EV 87044", label="Victor",
                  recording_key="generic:victor|EV|87044|", catalog_no="87044", title="E lucevan le stelle")
    add_statement(conn, external_id="b1", matrix_raw="3196-B", label="Brunswick",
                  recording_key="generic:brunswick||3196|B", catalog_no="3196", title="Some song")
    conn.commit()


def test_report_counts_merges_and_lost_recordings(catalogue_db, tmp_path):
    old_victor_pair(catalogue_db)
    write_report(catalogue_db, tmp_path)
    summary = {r["metric"]: r["value"] for r in read(tmp_path / "summary.csv")}
    assert summary["recordings_before"] == "3"
    assert summary["recordings_after"] == "1"
    assert summary["mentions_losing_recording"] == "1"
    merges = read(tmp_path / "new_merges_sample.csv")
    assert {r["new_key"] for r in merges} == {"label:14|EV|87044|"}
    assert {r["external_id"] for r in merges} == {"v1", "v2"}


def test_report_lists_label_candidates_and_writes_nothing(catalogue_db, tmp_path):
    old_victor_pair(catalogue_db)
    before = catalogue_db.execute("select id, recording_id, normalizer_version from mention order by id").fetchall()
    write_report(catalogue_db, tmp_path)
    labels = read(tmp_path / "label_candidates.csv")
    assert labels[0]["label_id"] == "14" and labels[0]["mentions"] == "2"
    assert catalogue_db.execute("select id, recording_id, normalizer_version from mention order by id").fetchall() \
        == before
    assert (tmp_path / "cases.csv").exists() and (tmp_path / "catno_prefix_letters.csv").exists()

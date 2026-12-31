# Disc candidates: records of different sources with an equal catalogue key, scored.

import pytest

from catalogue import disc_candidates as dc
from catalogue.importers.model import IssueData
from catalogue.labels import parse_registry, sync_labels
from tests.catalogue_helpers import write_issues

REGISTRY = parse_registry(
    b"id,name,family,parent_id,dnb_label_code,discogs_ids,wikidata,aliases\n"
    b"1,RCA Victor,,,,,,\n2,Aeolian-Vocalion,,,,,,\n3,Ducretet Thomson,,,,,,\n"
    b"4,Victor,,,,,,\n5,Victor Red Seal,,4,,,,\n6,Odeon,lindstrom,,,,,\n")


@pytest.fixture
def db(catalogue_db, monkeypatch):
    monkeypatch.setattr(dc, "default_registry", lambda: REGISTRY)
    sync_labels(catalogue_db, REGISTRY)
    return catalogue_db


def record(conn, source, ext, label, catno, title="Flamingo", matrices=(), year=None, withdrawn=False, raw_key=False):
    rid = conn.execute(
        "insert into source_record (source_id, external_id, payload, payload_hash, title, withdrawn_at)"
        " select id, %s, '{}', 'h', %s, case when %s then now() end from source where code = %s returning id",
        (ext, title, withdrawn, source)).fetchone()["id"]
    for raw in matrices or [""]:
        rec = None
        if raw:
            key = f"generic:x|raw:{raw}" if raw_key else raw
            conn.execute("insert into recording (matrix_key, family, number) values (%s, 'generic', %s)"
                         " on conflict do nothing", (key, "" if raw_key else raw))
            rec = conn.execute("select id from recording where matrix_key = %s", (key,)).fetchone()["id"]
        conn.execute("insert into mention (source_record_id, matrix_raw, label, catalog_no, normalizer_version,"
                     " title, year_from, year_to, recording_id) values (%s, %s, %s, %s, '5', %s, %s, %s, %s)",
                     (rid, raw, label, catno, title, year, year, rec))
    write_issues(conn, REGISTRY, [(rid, [IssueData(label, catno)])])
    return rid


def rows(conn):
    return [dict(r) for r in conn.execute(
        "select a.external_id ext_a, b.external_id ext_b, c.relation, c.status, c.evidence, c.catalog_key"
        " from disc_candidate c join source_record a on a.id = c.record_a join source_record b on b.id = c.record_b"
        " order by c.record_a, c.record_b")]


def test_same_number_different_label_is_no_pair(db):
    record(db, "bnf", "b1", "RCA Victor", "M 1044")
    record(db, "dnb", "d1", "Aeolian-Vocalion", "M-1044")
    dc.build(db)
    assert rows(db) == []


def test_equal_key_with_similar_titles_is_confirmed(db):
    record(db, "discogs", "g1", "Ducretet Thomson", "Y 8752", title="La vie en rose")
    record(db, "bnf", "b1", "DUCRETET THOMSON", "Y8752", title="La Vie en rose / Hymne")
    dc.build(db)
    [r] = rows(db)
    assert (r["relation"], r["status"], r["catalog_key"]) == ("same_label", "confirmed", "label:3|Y|8752|")
    assert "title" in r["evidence"]


def test_same_source_withdrawn_and_placeholder_give_no_pair(db):
    record(db, "dnb", "d1", "Odeon", "O-100")
    record(db, "dnb", "d2", "Odeon", "O 100")
    record(db, "bnf", "b1", "Odeon", "O-100", withdrawn=True)
    record(db, "discogs", "g1", "ZZ [Label unbekannt]", "O-100")
    record(db, "slub", "s1", "Not On Label", "O-100")
    dc.build(db)
    assert rows(db) == []


def test_parent_and_child_label_is_candidate(db):
    record(db, "bnf", "b1", "Victor", "M 1044", matrices=["CS 1"])
    record(db, "discogs", "g1", "Victor Red Seal", "M-1044", matrices=["CS 1"])
    dc.build(db)
    [r] = rows(db)
    assert (r["relation"], r["status"]) == ("parent_child", "candidate")
    assert "shared_matrix" in r["evidence"]


def test_equal_key_with_disjoint_matrices_is_candidate(db):
    record(db, "bnf", "b1", "Odeon", "O-100", matrices=["Be 1"])
    record(db, "dnb", "d1", "Odeon", "O 100", matrices=["Be 2"])
    dc.build(db)
    [r] = rows(db)
    assert r["status"] == "candidate" and "matrices_disjoint" in r["evidence"]


def test_equal_key_with_differently_written_raw_matrices_is_confirmed(db):
    # A value no rule parses becomes a raw-key recording; two spellings of it are no
    # evidence of different matrices.
    record(db, "discogs", "c1", "Odeon", "O-100", matrices=["(CHAX 76-2A)"], raw_key=True)
    record(db, "dnb", "d1", "Odeon", "O 100", matrices=["CHAX 76-2A"], raw_key=True)
    dc.build(db)
    [r] = rows(db)
    assert r["status"] == "confirmed" and "matrices_disjoint" not in r["evidence"]


def test_hand_rejection_survives_rebuild_and_rebuild_is_stable(db):
    a = record(db, "discogs", "g1", "Ducretet Thomson", "Y 8752")
    b = record(db, "bnf", "b1", "Ducretet Thomson", "Y 8752")
    record(db, "dnb", "d1", "Ducretet Thomson", "Y-8752")
    dc.build(db)
    dc.record_disc_decision(db, b, a, "rejected", "owner", "different pressing")
    dc.build(db)
    first = rows(db)
    assert {(r["ext_a"], r["ext_b"]): r["status"] for r in first}[("g1", "b1")] == "rejected"
    dc.build(db)
    assert rows(db) == first
    decision = db.execute("select * from disc_match_decision").fetchone()
    assert (decision["label_a"], decision["catalog_a"]) in {("Ducretet Thomson", "Y 8752")}


def test_large_groups_are_skipped_and_counted(db):
    for n in range(3):
        record(db, ["bnf", "dnb", "discogs"][n], f"x{n}", "Odeon", "O-100")
    counts = dc.build(db, max_group=2)
    assert rows(db) == [] and counts["skipped_groups"] == 1


def test_report_lists_counts_and_conflicts(db):
    record(db, "bnf", "b1", "Odeon", "O-100", matrices=["Be 1"], title="Erster Titel")
    record(db, "dnb", "d1", "Odeon", "O 100", matrices=["Be 2"], title="Zweiter Titel")
    dc.build(db)
    text = dc.report(db)
    assert "bnf / dnb" in text and "candidate" in text and "Zweiter Titel" in text


def test_same_source_decision_not_in_candidates(db):
    a = record(db, "dnb", "d1", "Odeon", "O-100")
    b = record(db, "dnb", "d2", "Odeon", "O-101")
    dc.build(db)
    dc.record_disc_decision(db, a, b, "confirmed", "owner")
    dc.build(db)
    assert rows(db) == []


@pytest.mark.parametrize("derived", ["work_composer", "dominant_name", "title_person", "disc_side"])
def test_derived_person_links_are_no_shared_person(db, derived):
    # #299 (owner, 2026-12-25): a person linked by rule W comes from the work link, not from the
    # record; it does not count as shared_person evidence for a disc pair.
    pid = db.execute("insert into person (name) values ('Wagner, Richard') returning id").fetchone()["id"]
    a = record(db, "dnb", "a1", "Odeon", "100")
    b = record(db, "slub", "b1", "Odeon", "100")
    for rid, method in ((a, derived), (b, "authority")):
        mid = db.execute("select id from mention where source_record_id = %s", (rid,)).fetchone()["id"]
        db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, link_method)"
                   " values (%s, 1, 'Wagner', %s, %s)", (mid, pid, method))
    sides = dc._sides(db, [a, b])
    assert sides[a]["persons"] == set() and sides[b]["persons"] == {pid}


@pytest.mark.parametrize("method, expected", [("unique_name", False), ("authority", True)])
def test_ensemble_name_link_is_no_shared_person(db, method, expected):
    # #266: an ensemble linked by name is no evidence; its authority link still is.
    pid = db.execute("insert into person (name, kind) values ('Chor X', 'ensemble') returning id").fetchone()["id"]
    a = record(db, "dnb", "a1", "Odeon", "100")
    b = record(db, "slub", "b1", "Odeon", "100")
    for rid in (a, b):
        mid = db.execute("select id from mention where source_record_id = %s", (rid,)).fetchone()["id"]
        db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, role_category,"
                   " link_method) values (%s, 1, 'Chor X', %s, 'ensemble', %s)", (mid, pid, method))
    sides = dc._sides(db, [a, b])
    assert (pid in sides[a]["persons"]) is expected and (pid in sides[b]["persons"]) is expected


def test_credit_without_role_category_still_counts_as_shared_person(db):
    # #266: role_category is nullable; the ensemble condition must not drop NULL-role name links.
    pid = db.execute("insert into person (name) values ('Caruso') returning id").fetchone()["id"]
    a = record(db, "dnb", "a1", "Odeon", "100")
    mid = db.execute("select id from mention where source_record_id = %s", (a,)).fetchone()["id"]
    db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, link_method)"
               " values (%s, 1, 'Caruso', %s, 'unique_name')", (mid, pid))
    assert dc._sides(db, [a])[a]["persons"] == {pid}

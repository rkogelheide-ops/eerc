# The merge-recordings job (issue #104 part a): recordings with the same matrix in different
# label scopes are merged on strong evidence, reversibly (recording_link, own_recording_id).

from catalogue.importers.flow import run_import
from catalogue.merge_recordings import merge_recordings
from tests.integration.catalogue.test_recording_evidence_db import Holding, credit, mention_of, rec, tosca


def caruso(conn):
    return conn.execute("insert into person (name) values ('Caruso, Enrico') returning id").fetchone()["id"]


def strong_tosca(conn, *extra):
    """Victor and HMV 'A 8346' with a similar title and a shared performer: (target, merged-away)."""
    v, h = tosca(conn, *extra)
    p = caruso(conn)
    credit(conn, "v", p, "authority", role="vocal")
    credit(conn, "h", p, "unique_name")
    conn.commit()
    return min(v, h), max(v, h)       # one mention each: the lowest id is the target


def mentions_by_recording(conn):
    return {r["id"]: (r["recording_id"], r["own_recording_id"])
            for r in conn.execute("select id, recording_id, own_recording_id from mention")}


def test_strong_pair_merges_and_redirects(catalogue_db):
    a, b = strong_tosca(catalogue_db)
    result = merge_recordings(catalogue_db)

    assert result == {"pairs": 1, "strong": 1, "weak": 0, "groups": 1, "held_back": 0,
                      "merged": 1, "undone": 0, "moved_mentions": 1}
    assert {m["recording_id"] for m in catalogue_db.execute("select recording_id from mention")} == {a}
    assert [r["own_recording_id"] for r in catalogue_db.execute(
        "select own_recording_id from mention where own_recording_id is not null")] == [b]
    link = catalogue_db.execute("select * from recording_link").fetchall()
    assert [(r["from_id"], r["into_id"], r["origin"]) for r in link] == [(b, a, "evidence")]
    [pair] = link[0]["evidence"]["pairs"]
    assert (pair["a"], pair["b"], pair["performer"], pair["work"]) == (a, b, True, False)
    assert pair["title"] >= 0.15
    assert [(r["old_id"], r["new_id"]) for r in catalogue_db.execute(
        "select old_id, new_id from recording_redirect")] == [(b, a)]
    # The merged-away row stays, so an undo gives the key its old id back.
    assert catalogue_db.execute("select count(*) n from recording where id = %s", (b,)).fetchone()["n"] == 1
    note = catalogue_db.execute("select note from import_run where source_id is null").fetchone()["note"]
    assert note.startswith("merge-recordings")


def tosca_id(conn, external_id):
    return conn.execute("select coalesce(m.own_recording_id, m.recording_id) k from mention m"
                        " join source_record r on r.id = m.source_record_id where r.external_id = %s",
                        (external_id,)).fetchone()["k"]


def test_weak_pair_is_not_merged(catalogue_db):
    tosca(catalogue_db)              # similar title, no performer or work: weak
    catalogue_db.commit()
    before = mentions_by_recording(catalogue_db)
    result = merge_recordings(catalogue_db)

    assert (result["pairs"], result["strong"], result["weak"], result["merged"]) == (1, 0, 1, 0)
    assert mentions_by_recording(catalogue_db) == before
    assert catalogue_db.execute("select count(*) n from recording_link").fetchone()["n"] == 0
    assert catalogue_db.execute("select count(*) n from recording_redirect").fetchone()["n"] == 0
    assert catalogue_db.execute("select count(*) n from import_run where source_id is null").fetchone()["n"] == 0


def test_rerun_changes_nothing(catalogue_db):
    strong_tosca(catalogue_db)
    merge_recordings(catalogue_db)
    state = mentions_by_recording(catalogue_db)
    result = merge_recordings(catalogue_db)

    assert (result["merged"], result["undone"], result["moved_mentions"]) == (0, 0, 0)
    assert (result["strong"], result["groups"]) == (1, 1)
    assert mentions_by_recording(catalogue_db) == state
    assert catalogue_db.execute("select count(*) n from import_run where source_id is null").fetchone()["n"] == 1


def test_rerun_moves_mentions_that_came_back(catalogue_db):
    # renormalize or an import may put a mention back on its own recording: the run moves it again.
    a, b = strong_tosca(catalogue_db)
    merge_recordings(catalogue_db)
    catalogue_db.execute("update mention set recording_id = own_recording_id, own_recording_id = null"
                         " where own_recording_id is not null")
    catalogue_db.commit()
    result = merge_recordings(catalogue_db)

    assert (result["merged"], result["undone"], result["moved_mentions"]) == (0, 0, 1)
    assert {m["recording_id"] for m in catalogue_db.execute("select recording_id from mention")} == {a}


def test_vanished_evidence_undoes_merge(catalogue_db):
    a, b = strong_tosca(catalogue_db)
    merge_recordings(catalogue_db)
    other = "h" if tosca_id(catalogue_db, "h") == b else "v"
    catalogue_db.execute("update mention set title = 'Ridi, pagliaccio' where id = %s",
                         (mention_of(catalogue_db, other),))
    catalogue_db.commit()
    result = merge_recordings(catalogue_db)

    assert (result["strong"], result["groups"], result["merged"], result["undone"], result["moved_mentions"]) == \
        (0, 0, 0, 1, 1)
    row = catalogue_db.execute("select recording_id, own_recording_id from mention where id = %s",
                               (mention_of(catalogue_db, other),)).fetchone()
    assert (row["recording_id"], row["own_recording_id"]) == (b, None)     # row b keeps its id
    assert catalogue_db.execute("select count(*) n from recording_link").fetchone()["n"] == 0
    assert catalogue_db.execute("select count(*) n from recording_redirect").fetchone()["n"] == 0


def test_undo_keeps_redirect_when_old_recording_has_no_mentions(catalogue_db):
    # Ruling 3: the old URL still leads somewhere when the key has no mentions any more.
    a, b = strong_tosca(catalogue_db)
    merge_recordings(catalogue_db)
    # Key b loses its only mention: no pair any more, the stored link is no longer desired.
    catalogue_db.execute("delete from mention_person where mention_id in"
                         " (select id from mention where own_recording_id = %s)", (b,))
    catalogue_db.execute("delete from mention where own_recording_id = %s", (b,))
    catalogue_db.commit()
    result = merge_recordings(catalogue_db)

    assert (result["undone"], result["moved_mentions"]) == (1, 0)
    assert catalogue_db.execute("select count(*) n from recording_link").fetchone()["n"] == 0
    assert [(r["old_id"], r["new_id"]) for r in catalogue_db.execute(
        "select old_id, new_id from recording_redirect")] == [(b, a)]


def test_decision_links_are_left_alone(catalogue_db):
    a, b = tosca(catalogue_db)        # weak only: no evidence link desired
    catalogue_db.execute("insert into recording_link (from_id, into_id, origin) values (%s, %s, 'decision')",
                         (max(a, b), min(a, b)))
    catalogue_db.commit()
    result = merge_recordings(catalogue_db)

    assert result["undone"] == 0
    assert catalogue_db.execute("select origin from recording_link").fetchone()["origin"] == "decision"


def test_dry_run_writes_nothing(catalogue_db):
    strong_tosca(catalogue_db)
    before = mentions_by_recording(catalogue_db)
    result = merge_recordings(catalogue_db, dry_run=True, limit=10, batch_size=1)

    assert (result["strong"], result["merged"], result["moved_mentions"]) == (1, 1, 1)
    catalogue_db.rollback()
    assert mentions_by_recording(catalogue_db) == before
    for table in ("recording_link", "recording_redirect"):
        assert catalogue_db.execute(f"select count(*) n from {table}").fetchone()["n"] == 0
    assert catalogue_db.execute("select count(*) n from import_run where source_id is null").fetchone()["n"] == 0


def test_group_goes_to_recording_with_most_mentions(catalogue_db):
    # Two HMV mentions on one key, one Victor mention on the other: the HMV recording is the target.
    a, b = strong_tosca(catalogue_db, rec("h2", "HMV", "A 8346", "E lucevan le stelle"))
    h = tosca_id(catalogue_db, "h")
    v = tosca_id(catalogue_db, "v")
    merge_recordings(catalogue_db)

    assert {m["recording_id"] for m in catalogue_db.execute("select recording_id from mention")} == {h}
    assert [(r["from_id"], r["into_id"]) for r in catalogue_db.execute(
        "select from_id, into_id from recording_link")] == [(v, h)]


def test_merge_in_several_commit_batches(catalogue_db):
    # Two independent strong groups, one group per commit batch.
    strong_tosca(catalogue_db)
    run_import(catalogue_db, Holding, [rec("v2", "Victor", "A 9000", "Vesti la giubba"),
                                          rec("h2", "HMV", "A 9000", "Vesti la giubba")], complete=False)
    p = catalogue_db.execute("select id from person").fetchone()["id"]
    credit(catalogue_db, "v2", p, "authority")
    credit(catalogue_db, "h2", p, "authority")
    catalogue_db.commit()
    result = merge_recordings(catalogue_db, batch_size=1)

    assert (result["pairs"], result["groups"], result["merged"], result["moved_mentions"]) == (2, 2, 2, 2)
    assert catalogue_db.execute("select count(*) n from recording_link").fetchone()["n"] == 2



def test_target_change_moves_group_without_redirect_cycle(catalogue_db):
    # After the merge b's key gains two mentions: b becomes the target, a is merged into b.
    a, b = strong_tosca(catalogue_db)
    merge_recordings(catalogue_db)
    hmv = tosca_id(catalogue_db, "h")
    other = "v" if hmv == b else "h"
    label = catalogue_db.execute("select label from mention where id = %s",
                                 (mention_of(catalogue_db, "h" if hmv == b else "v"),)).fetchone()["label"]
    run_import(catalogue_db, Holding, [rec("x1", label, "A 8346", "E lucevan le stelle"),
                                       rec("x2", label, "A 8346", "E lucevan le stelle")], complete=False)
    catalogue_db.commit()
    result = merge_recordings(catalogue_db)

    assert (result["merged"], result["undone"]) == (1, 1)
    assert {m["recording_id"] for m in catalogue_db.execute("select recording_id from mention")} == {b}
    assert tosca_id(catalogue_db, other) == a
    assert [(r["from_id"], r["into_id"]) for r in catalogue_db.execute(
        "select from_id, into_id from recording_link")] == [(a, b)]
    assert [(r["old_id"], r["new_id"]) for r in catalogue_db.execute(
        "select old_id, new_id from recording_redirect")] == [(a, b)]

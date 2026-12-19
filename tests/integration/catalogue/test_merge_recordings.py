# The merge-recordings job (issue #104 part a): recordings with the same matrix in different
# label scopes are merged on strong evidence, reversibly (recording_link, own_recording_id).

import pytest

from catalogue.importers.flow import run_import
from catalogue.merge_recordings import merge_recordings
from tests.integration.catalogue.test_recording_evidence_db import (
    Holding, credit, mention_of, rec, recording_of, tosca,
)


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


def test_name_linking_after_merge_keeps_the_evidence(catalogue_db):
    # Name-link context is the key's own recording: after the merge the merged-away key's
    # credit must not become `recording_context` from the target's authority credit, or the
    # next run loses the performer evidence and undoes the merge (flip-flop).
    from catalogue.name_linking import link_by_name

    v, h = tosca(catalogue_db)
    p = caruso(catalogue_db)
    credit(catalogue_db, "v", p, "authority", role="vocal")
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, role_category)"
                         " values (%s, 1, 'Enrico Caruso', 'performer')", (mention_of(catalogue_db, "h"),))
    catalogue_db.commit()
    link_by_name(catalogue_db)
    assert h_method(catalogue_db) == "unique_name"
    assert merge_recordings(catalogue_db)["merged"] == 1

    link_by_name(catalogue_db)
    assert h_method(catalogue_db) == "unique_name"
    result = merge_recordings(catalogue_db)
    assert (result["strong"], result["merged"], result["undone"]) == (1, 0, 0)


def h_method(conn):
    return conn.execute("select mp.link_method from mention_person mp join mention m on m.id = mp.mention_id"
                        " join source_record r on r.id = m.source_record_id where r.external_id = 'h'"
                        ).fetchone()["link_method"]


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


# Task 7: import, hand decisions, search and renormalize follow the links.

def merged_side(conn, b):
    """(external id, label) of the tosca record whose key b was merged away."""
    return ("h", "HMV") if tosca_id(conn, "h") == b else ("v", "Victor")


def mention_row(conn, external_id):
    return conn.execute("select m.recording_id, m.own_recording_id, m.link_status, m.link_method from mention m"
                        " join source_record r on r.id = m.source_record_id where r.external_id = %s",
                        (external_id,)).fetchone()


def test_import_after_merge_lands_on_target(catalogue_db):
    a, b = strong_tosca(catalogue_db)
    merge_recordings(catalogue_db)
    _, label = merged_side(catalogue_db, b)
    run_import(catalogue_db, Holding, [rec("x", label, "A 8346", "E lucevan le stelle")], complete=False)
    catalogue_db.commit()

    row = mention_row(catalogue_db, "x")
    assert (row["recording_id"], row["own_recording_id"]) == (a, b)
    assert row["link_status"] is not None


def test_hand_confirmed_mention_follows_merge_and_undo(catalogue_db):
    from catalogue.decisions import record_decision
    from catalogue.importers.model import SourceRecord

    a, b = strong_tosca(catalogue_db)
    ext, label = merged_side(catalogue_db, b)
    record_decision(catalogue_db, mention_of(catalogue_db, ext), b, "confirmed", "test")
    merge_recordings(catalogue_db)
    row = mention_row(catalogue_db, ext)
    assert (row["recording_id"], row["own_recording_id"]) == (a, b)
    assert (row["link_status"], row["link_method"]) == ("confirmed", "manual")

    # A changed record is derived again: the decision puts it on the target, as b's.
    title = catalogue_db.execute("select title from mention where id = %s",
                                 (mention_of(catalogue_db, ext),)).fetchone()["title"]
    changed = SourceRecord(ext, {"mentions": [{
        "matrix_raw": "A 8346", "label": label, "catalog_no": None, "title": title, "date_text": "1910",
        "year_from": 1910, "year_to": 1910, "catalog_url": None}]})
    run_import(catalogue_db, Holding, [changed], complete=False)
    catalogue_db.commit()
    row = mention_row(catalogue_db, ext)
    assert (row["recording_id"], row["own_recording_id"]) == (a, b)
    assert (row["link_status"], row["link_method"]) == ("confirmed", "manual")

    # The re-derived mention lost its credit: the pair is weak, the merge is undone.
    result = merge_recordings(catalogue_db)
    assert result["undone"] == 1
    row = mention_row(catalogue_db, ext)
    assert (row["recording_id"], row["own_recording_id"]) == (b, None)
    assert (row["link_status"], row["link_method"]) == ("confirmed", "manual")


def test_hand_rejected_link_holds_after_merge(catalogue_db):
    from catalogue.decisions import record_decision

    a, b = strong_tosca(catalogue_db)
    ext, label = merged_side(catalogue_db, b)
    merge_recordings(catalogue_db)
    run_import(catalogue_db, Holding, [rec("x", label, "A 8346", "E lucevan le stelle")], complete=False)
    record_decision(catalogue_db, mention_of(catalogue_db, "x"), b, "rejected", "test")

    row = mention_row(catalogue_db, "x")
    assert (row["recording_id"], row["own_recording_id"], row["link_status"]) == (None, None, "rejected")


def test_matrix_search_finds_merged_key(catalogue_db):
    from catalogue.web.queries.search import _hits
    from catalogue.web.search_input import ParsedQuery

    a, b = strong_tosca(catalogue_db)
    merge_recordings(catalogue_db)
    key_b = catalogue_db.execute("select matrix_key from recording where id = %s", (b,)).fetchone()["matrix_key"]
    q = ParsedQuery(text="zzzq", label=None, family=None, rest="", number_like=False,
                    matrix_keys=frozenset({key_b}))

    discs, _, _, matrix_recordings, _ = _hits(catalogue_db, q)
    assert matrix_recordings == {a}
    assert len(discs) == 2               # both records of the merged recording


def test_renormalize_then_merge_keeps_groups_and_ids(catalogue_db):
    from catalogue.renormalize import renormalize

    a, b = strong_tosca(catalogue_db)
    merge_recordings(catalogue_db)
    merged = mentions_by_recording(catalogue_db)
    links = catalogue_db.execute("select from_id, into_id, origin from recording_link").fetchall()
    catalogue_db.execute("update mention set normalizer_version = 'old'")
    catalogue_db.commit()

    result = renormalize(catalogue_db)
    assert result["unmerged"] == 1
    # The mentions are back on their own recordings; the links stay for merge-recordings.
    assert {r["recording_id"] for r in catalogue_db.execute("select recording_id from mention")} == {a, b}
    assert catalogue_db.execute("select count(*) n from mention where own_recording_id is not null"
                                ).fetchone()["n"] == 0
    assert catalogue_db.execute("select from_id, into_id, origin from recording_link").fetchall() == links

    result = merge_recordings(catalogue_db)
    assert (result["merged"], result["undone"], result["moved_mentions"]) == (0, 0, 1)
    assert mentions_by_recording(catalogue_db) == merged
    assert catalogue_db.execute("select from_id, into_id, origin from recording_link").fetchall() == links
    assert [(r["old_id"], r["new_id"]) for r in catalogue_db.execute(
        "select old_id, new_id from recording_redirect")] == [(b, a)]


def links_are_consistent(conn):
    rows = conn.execute("select l.from_id, l.into_id, f.id f, i.id i from recording_link l"
                        " left join recording f on f.id = l.from_id left join recording i on i.id = l.into_id"
                        ).fetchall()
    return all(r["f"] is not None and r["i"] is not None and r["from_id"] != r["into_id"] for r in rows)


@pytest.mark.parametrize("side", ["from", "into"])
def test_renormalize_merge_of_linked_rows_keeps_links_valid(catalogue_db, side):
    # Ruling 6: renormalize deletes the losing row of a merge; links must not point at it.
    from catalogue.labels import default_registry
    from catalogue.renormalize import renormalize, stored_key_for

    # Keys 'A 8347' first, so their recordings have the lowest ids and survive the merge.
    run_import(catalogue_db, Holding, [rec("cv", "Victor", "A 8347", "Celeste Aida"),
                                       rec("ch", "HMV", "A 8347", "Vesti la giubba")], complete=False)
    run_import(catalogue_db, Holding, [rec("v", "Victor", "A 8346", "E lucevan le stelle"),
                                       rec("h", "HMV", "A 8346", "Tosca: E lucevan le stelle")], complete=False)
    p = caruso(catalogue_db)
    credit(catalogue_db, "v", p, "authority", role="vocal")
    credit(catalogue_db, "h", p, "unique_name")
    catalogue_db.commit()
    merge_recordings(catalogue_db)
    [link] = catalogue_db.execute("select from_id, into_id from recording_link").fetchall()
    loser = link["from_id"] if side == "from" else link["into_id"]
    ext = "h" if tosca_id(catalogue_db, "h") == loser else "v"
    label = "HMV" if ext == "h" else "Victor"
    survivor = recording_of(catalogue_db, "c" + ext)
    base = stored_key_for(default_registry())

    def key_for(row):
        # The loser's 'A 8346' now keys as 'A 8347' of its label: it merges into that recording.
        moved = row["matrix_raw"] == "A 8346" and row["label"] == label
        return base({**row, "matrix_raw": "A 8347"} if moved else row)

    result = renormalize(catalogue_db, key_for=key_for, version="next")

    assert result["merged"] == 1
    assert catalogue_db.execute("select count(*) n from recording where id = %s", (loser,)).fetchone()["n"] == 0
    assert links_are_consistent(catalogue_db)
    stored = [(r["from_id"], r["into_id"]) for r in catalogue_db.execute("select from_id, into_id from recording_link")]
    assert stored == ([] if side == "from" else [(link["from_id"], survivor)])
    assert catalogue_db.execute("select count(*) n from mention where own_recording_id is not null"
                                ).fetchone()["n"] == 0
    merge_recordings(catalogue_db)
    assert links_are_consistent(catalogue_db)


def test_renormalize_merges_a_linked_pair_that_now_shares_a_key(catalogue_db):
    # Issue #196: merge-recordings linked v into h (h has more mentions, so the link runs from
    # the lower id into the higher). A rule change gives both the same key: renormalize merges
    # h into v (lowest id survives), and the link between them must go instead of becoming v -> v.
    from catalogue.labels import default_registry
    from catalogue.renormalize import renormalize, stored_key_for

    strong_tosca(catalogue_db, rec("h2", "HMV", "A 8346", "E lucevan le stelle"))
    v, h = tosca_id(catalogue_db, "v"), tosca_id(catalogue_db, "h")
    merge_recordings(catalogue_db)
    assert [(r["from_id"], r["into_id"]) for r in catalogue_db.execute(
        "select from_id, into_id from recording_link")] == [(v, h)]
    assert v < h
    base = stored_key_for(default_registry())

    def key_for(row):
        # The new rule reads Victor 'A 8346' in HMV's (Gramophone) scope: both recordings get one key.
        return base({**row, "label": "HMV", "label_id": None} if row["label"] == "Victor" else row)

    result = renormalize(catalogue_db, key_for=key_for, version="next")

    assert result["merged"] == 1
    assert catalogue_db.execute("select count(*) n from recording_link").fetchone()["n"] == 0
    assert {m["recording_id"] for m in catalogue_db.execute("select recording_id from mention")} == {v}
    assert catalogue_db.execute("select count(*) n from mention where own_recording_id is not null"
                                ).fetchone()["n"] == 0
    assert [(r["old_id"], r["new_id"]) for r in catalogue_db.execute(
        "select old_id, new_id from recording_redirect")] == [(h, v)]
    merge_recordings(catalogue_db)
    assert links_are_consistent(catalogue_db)


def test_renormalize_merge_moves_up_to_date_mentions_of_a_linked_loser(catalogue_db):
    # _merge's first statement: mentions merged away from the loser (on its link target, with
    # own_recording_id = loser) that renormalize did not take apart (not stale) come to the
    # survivor as its own; the link target is reported as touched.
    from catalogue.renormalize import _merge

    a, b = strong_tosca(catalogue_db)
    merge_recordings(catalogue_db)
    ext, _ = merged_side(catalogue_db, b)
    run_import(catalogue_db, Holding, [rec("s", "Decca", "B 1", "Celeste Aida")], complete=False)
    survivor = recording_of(catalogue_db, "s")

    touched = _merge(catalogue_db, b, survivor)

    assert touched == {a}
    row = mention_row(catalogue_db, ext)
    assert (row["recording_id"], row["own_recording_id"]) == (survivor, None)
    assert catalogue_db.execute("select count(*) n from recording_link").fetchone()["n"] == 0
    assert catalogue_db.execute("select count(*) n from recording where id = %s", (b,)).fetchone()["n"] == 0


def test_renormalize_keeps_hand_confirmed_mention_on_link_target(catalogue_db):
    # The merged-away row has the lower id: its batch puts the hand-confirmed mention back on
    # the target (the link row stays); the target's later batch must keep own_recording_id.
    from catalogue.decisions import record_decision
    from catalogue.renormalize import renormalize

    strong_tosca(catalogue_db, rec("h2", "HMV", "A 8346", "E lucevan le stelle"))
    v, h = tosca_id(catalogue_db, "v"), tosca_id(catalogue_db, "h")
    assert v < h
    record_decision(catalogue_db, mention_of(catalogue_db, "v"), v, "confirmed", "test")
    merge_recordings(catalogue_db)
    assert [(r["from_id"], r["into_id"]) for r in catalogue_db.execute(
        "select from_id, into_id from recording_link")] == [(v, h)]
    catalogue_db.execute("update mention set normalizer_version = 'old'")
    catalogue_db.commit()

    renormalize(catalogue_db, batch_size=1)

    row = mention_row(catalogue_db, "v")
    assert (row["recording_id"], row["own_recording_id"]) == (h, v)
    assert (row["link_status"], row["link_method"]) == ("confirmed", "manual")

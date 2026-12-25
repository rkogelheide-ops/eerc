# Stage B4 (issue #104 part a): recordings with the same matrix in different label scopes are
# merged once on strong evidence (recording_link, recording_redirect, own_recording_id).

from rebuild.stage_b_merges import run_recording_merges
from tests.integration.catalogue.test_recording_evidence_db import credit, rec, tosca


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


def merge(conn) -> dict:
    result = run_recording_merges(conn)
    conn.commit()
    return result


def mentions_by_recording(conn):
    return {r["id"]: (r["recording_id"], r["own_recording_id"])
            for r in conn.execute("select id, recording_id, own_recording_id from mention")}


def tosca_id(conn, external_id):
    return conn.execute("select coalesce(m.own_recording_id, m.recording_id) k from mention m"
                        " join source_record r on r.id = m.source_record_id where r.external_id = %s",
                        (external_id,)).fetchone()["k"]


def test_strong_pair_merges_and_redirects(catalogue_db):
    a, b = strong_tosca(catalogue_db)
    result = merge(catalogue_db)

    assert result == {"pairs": 1, "strong": 1, "weak": 0, "groups": 1, "held_back": 0,
                      "merged": 1, "moved_mentions": 1}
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
    # The merged-away row stays: its id keeps leading somewhere through the redirect.
    assert catalogue_db.execute("select count(*) n from recording where id = %s", (b,)).fetchone()["n"] == 1


def test_weak_pair_is_not_merged(catalogue_db):
    tosca(catalogue_db)              # similar title, no performer or work: weak
    catalogue_db.commit()
    before = mentions_by_recording(catalogue_db)
    result = merge(catalogue_db)

    assert (result["pairs"], result["strong"], result["weak"], result["merged"]) == (1, 0, 1, 0)
    assert mentions_by_recording(catalogue_db) == before
    assert catalogue_db.execute("select count(*) n from recording_link").fetchone()["n"] == 0
    assert catalogue_db.execute("select count(*) n from recording_redirect").fetchone()["n"] == 0


def test_group_goes_to_recording_with_most_mentions(catalogue_db):
    # Two HMV mentions on one key, one Victor mention on the other: the HMV recording is the target.
    strong_tosca(catalogue_db, rec("h2", "HMV", "A 8346", "E lucevan le stelle"))
    h = tosca_id(catalogue_db, "h")
    v = tosca_id(catalogue_db, "v")
    merge(catalogue_db)

    assert {m["recording_id"] for m in catalogue_db.execute("select recording_id from mention")} == {h}
    assert [(r["from_id"], r["into_id"]) for r in catalogue_db.execute(
        "select from_id, into_id from recording_link")] == [(v, h)]


def test_matrix_search_finds_merged_key(catalogue_db):
    from catalogue.web.queries.search import _hits
    from catalogue.web.search_input import ParsedQuery

    a, b = strong_tosca(catalogue_db)
    merge(catalogue_db)
    key_b = catalogue_db.execute("select matrix_key from recording where id = %s", (b,)).fetchone()["matrix_key"]
    q = ParsedQuery(text="zzzq", label=None, family=None, rest="", number_like=False,
                    matrix_keys=frozenset({key_b}))

    discs, _, _, matrix_recordings, _ = _hits(catalogue_db, q)
    assert matrix_recordings == {a}
    assert len(discs) == 2               # both records of the merged recording

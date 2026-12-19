from tests.rebuild_helpers import build_through

from rebuild.compare import compare, unexplained
from rebuild.db import connect_build
from rebuild.snapshot import snapshot
from rebuild.stage_b_merges import merge_links
from catalogue.recording_evidence import PairEvidence
from tests.rebuild.known_deviations import KNOWN_DEVIATIONS


def test_merges_match_today(rebuild_url, today_snapshot, fixture_store):
    schema = build_through(rebuild_url, "b4", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        build = snapshot(conn)
    c = compare(today_snapshot, build, kinds={"recording", "recording_own"})
    assert not unexplained(c.deviations, KNOWN_DEVIATIONS)
    assert c.kinds["recording"].member_agreement == 1.0 and c.kinds["recording_own"].member_agreement == 1.0
    assert c.links["recording"]["build"] == c.links["recording"]["today"]


def test_no_self_link_and_no_chain():
    # a-b and b-c join one group; c has the most mentions and becomes the target
    strong = [PairEvidence(1, 2, "gramophone", "odeon", 0.9, True, False),
              PairEvidence(2, 3, "odeon", "pathe", 0.9, True, False)]
    links = merge_links(strong, {1: 1, 2: 1, 3: 5})
    assert sorted((f, i) for f, i, _ in links) == [(1, 3), (2, 3)]
    froms = {f for f, _, _ in links}
    assert all(f != i for f, i, _ in links) and not froms & {i for _, i, _ in links}


def test_fixture_build_has_no_self_link_and_no_chain(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b4", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        links = conn.execute("select count(*) n from recording_link").fetchone()["n"]
        own = conn.execute("select count(*) n from recording_link where from_id = into_id").fetchone()["n"]
        chains = conn.execute("select count(*) n from recording_link a join recording_link b"
                              " on a.into_id = b.from_id").fetchone()["n"]
        redirects = conn.execute("select count(*) n from recording_redirect").fetchone()["n"]
    assert own == 0 and chains == 0 and redirects == links


def test_merge_moves_mentions_and_writes_link_and_redirect(rebuild_url, monkeypatch):
    import rebuild.stage_b_merges as merges
    from rebuild.stage_b_recordings import run_recordings
    schema = build_through(rebuild_url, "a")
    with connect_build(schema, rebuild_url) as conn:
        run_recordings(conn)
        a, b = [r["id"] for r in conn.execute(
            "select recording_id id from mention where recording_id is not null"
            " group by 1 order by count(*) desc, 1 limit 2")]
        pair = PairEvidence(min(a, b), max(a, b), "x", "y", 0.9, True, False)
        monkeypatch.setattr(merges, "candidate_pairs", lambda conn: [(pair.a, pair.b)])
        monkeypatch.setattr(merges, "pair_evidence", lambda conn, pairs: [pair])
        monkeypatch.setattr(merges, "classify", lambda e: "strong")
        moved_from = conn.execute("select count(*) n from mention where recording_id = %s", (b,)).fetchone()["n"]
        result = merges.run_recording_merges(conn)
        on_a = conn.execute("select count(*) n, count(own_recording_id) own, count(link_status) linked"
                            " from mention where recording_id = %s", (a,)).fetchone()
        left = conn.execute("select count(*) n from mention where recording_id = %s", (b,)).fetchone()["n"]
        link = conn.execute("select from_id, into_id from recording_link").fetchall()
        redirect = conn.execute("select old_id, new_id from recording_redirect").fetchall()
    assert result["merged"] == 1 and result["moved_mentions"] == moved_from and left == 0
    assert on_a["own"] == moved_from and on_a["linked"] == on_a["n"]
    assert link == [{"from_id": b, "into_id": a}] and redirect == [{"old_id": b, "new_id": a}]

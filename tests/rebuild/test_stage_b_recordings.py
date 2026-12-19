from dataclasses import replace

from tests.rebuild_helpers import build_through

from rebuild.compare import compare
from rebuild.db import connect_build
from rebuild.snapshot import snapshot


def _before_merges(today):
    """Today's snapshot with each mention's recording as it was before the cross-label merges."""
    return replace(today, groups={**today.groups, "recording": today.groups["recording_own"]})


def test_recordings_and_links_match_today(rebuild_url, today_snapshot):
    schema = build_through(rebuild_url, "b1")
    with connect_build(schema, rebuild_url) as conn:
        build = snapshot(conn)
    c = compare(_before_merges(today_snapshot), build, kinds={"recording"})
    assert c.kinds["recording"].member_agreement == 1.0 and not c.deviations
    # today's links of merged mentions were evaluated again after the merge: compare the others
    unmerged = [m for m, g in today_snapshot.groups["recording"].items()
                if g == today_snapshot.groups["recording_own"][m]]
    assert unmerged
    assert {m: build.methods["recording"][m] for m in unmerged} == \
           {m: today_snapshot.methods["recording"][m] for m in unmerged}


def test_every_linked_mention_gets_a_link_status(rebuild_url):
    schema = build_through(rebuild_url, "b1")
    with connect_build(schema, rebuild_url) as conn:
        open_ = conn.execute("select count(*) n from mention where recording_id is not null"
                             " and link_status is null").fetchone()["n"]
        linked = conn.execute("select count(*) n from mention where link_status is not null").fetchone()["n"]
    assert open_ == 0 and linked > 0


def test_b1_reports_progress(rebuild_url, caplog):
    import logging
    schema = build_through(rebuild_url, "a")
    with caplog.at_level(logging.INFO), connect_build(schema, rebuild_url) as conn:
        from rebuild.stage_b_recordings import run_recordings
        counts = run_recordings(conn)
    assert f"B1 recordings: {counts['recordings']}/{counts['recordings']}" in caplog.text

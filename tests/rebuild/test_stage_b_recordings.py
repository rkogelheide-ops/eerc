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


def test_a_withdrawn_mention_is_not_the_anchor(rebuild_url):
    from catalogue.importers.model import MentionData, SourceRecord
    from rebuild.db import create_build_schema
    from rebuild.stage_a import run_stage_a
    from rebuild.stage_b_recordings import run_recordings

    class Holding:
        SOURCE_CODE = "dnb"

        @staticmethod
        def derive(payload):
            return [MentionData(matrix_raw="Be 100", label="Odeon", catalog_no=None, title=payload["title"],
                                date_text=None, year_from=None, year_to=None, catalog_url=None)]

    class Discography(Holding):
        SOURCE_CODE = "discogs"

    def status(conn, external_id):
        return conn.execute("select m.link_status from mention m join source_record r on r.id = m.source_record_id"
                            " where r.external_id = %s", (external_id,)).fetchone()["link_status"]

    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, {"dnb": [SourceRecord("h", {"title": "Vier Worte"})],
                                      "discogs": [SourceRecord("d", {"title": "Ave Maria"})]},
                workers=1, importers={"dnb": Holding, "discogs": Discography})
    with connect_build(schema, rebuild_url) as conn:
        run_recordings(conn)
        conn.commit()
        assert status(conn, "d") == "candidate"            # the holding record is the anchor
        conn.execute("update source_record set withdrawn_at = now() where external_id = 'h'")
        run_recordings(conn)
        assert status(conn, "d") == "confirmed"            # withdrawn: the discography mention anchors

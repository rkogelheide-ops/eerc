from tests.rebuild_helpers import build_through

from rebuild.compare import compare, unexplained
from rebuild.db import connect_build
from rebuild.snapshot import snapshot
from tests.rebuild.known_deviations import KNOWN_DEVIATIONS


def test_works_link_sides_as_today(rebuild_url, today_snapshot, fixture_store):
    schema = build_through(rebuild_url, "b3", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        build = snapshot(conn)
        local = conn.execute("select count(*) n from work where origin = 'local'").fetchone()["n"]
        no_work = conn.execute("select count(*) n from mention_no_work").fetchone()["n"]
    c = compare(today_snapshot, build, kinds={"works"})
    assert not unexplained(c.deviations, KNOWN_DEVIATIONS)
    assert c.kinds["works"].member_agreement == 1.0
    assert c.links["works"]["build"] == c.links["works"]["today"]
    assert local > 0 and no_work >= 0


def test_works_write_no_incremental_state(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b3", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        state = conn.execute("select (select count(*) from mention_work_state) + (select count(*) from work_recheck)"
                             " + (select count(*) from work_redirect) n").fetchone()["n"]
    assert state == 0

from tests.rebuild_helpers import build_through

from rebuild.compare import compare, unexplained
from rebuild.db import connect_build
from rebuild.snapshot import snapshot
from tests.rebuild.known_deviations import KNOWN_DEVIATIONS


def test_discs_group_records_as_today(rebuild_url, today_snapshot, today_conn, fixture_store):
    schema = build_through(rebuild_url, "b5", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        build = snapshot(conn)
        candidates = conn.execute("select count(*) n from disc_candidate").fetchone()["n"]
        orphans = conn.execute("select count(*) n from disc d where not exists (select 1 from source_record r"
                               " where r.disc_id = d.id) and not exists (select 1 from disc_redirect x"
                               " where x.old_id = d.id)").fetchone()["n"]
    c = compare(today_snapshot, build, kinds={"disc"})
    assert not unexplained(c.deviations, KNOWN_DEVIATIONS)
    assert c.kinds["disc"].member_agreement == 1.0
    assert any(len(g) > 1 for g in _groups(build.groups["disc"]))     # the fixtures merge some discs
    assert candidates == today_conn.execute("select count(*) n from disc_candidate").fetchone()["n"]
    assert orphans == 0


def _groups(members):
    by_group = {}
    for member, groups in members.items():
        for g in groups:
            by_group.setdefault(g, set()).add(member)
    return by_group.values()

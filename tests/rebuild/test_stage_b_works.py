from tests.rebuild_helpers import build_through

from catalogue.works.duplicates import load_anchors, plan_merges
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
                             " n").fetchone()["n"]
        # work_redirect holds the duplicate merges and nothing else: every redirect points to a surviving
        # anchor work, and the plan over the works that are left has nothing more to merge
        redirects = {(r["new_id"], r["old_id"]) for r in conn.execute("select new_id, old_id from work_redirect")}
        survivors = {a.id for a in load_anchors(conn)}
        remaining = plan_merges(load_anchors(conn))
    assert state == 0
    assert all(keep in survivors for keep, _ in redirects)
    assert remaining == []


def test_works_do_not_depend_on_the_order_of_the_snapshot(rebuild_url, fixture_store):
    # #208: staging's snapshot lists the same records in another order than the local copy, and
    # 25 sides linked to other works. The links must follow from the content alone.
    from tests.works_helpers import GND_LINES
    builds = []
    for n, lines in ((1, GND_LINES), (2, list(reversed(GND_LINES)))):
        schema = build_through(rebuild_url, "b3", n=n, store=fixture_store, works_lines=lines)
        with connect_build(schema, rebuild_url) as conn:
            builds.append(snapshot(conn))
            gnd = {r["id"]: r["gnd"] for r in conn.execute("select id, coalesce(gnd, work_key) gnd from work")}
        builds[-1] = (builds[-1], gnd)
    (a, gnd_a), (b, gnd_b) = builds
    assert gnd_a == gnd_b          # every work gets the same id: ties between works go the same way
    links_a = {m: {gnd_a[w] for w in ws} for m, ws in a.groups["works"].items()}
    links_b = {m: {gnd_b[w] for w in ws} for m, ws in b.groups["works"].items()}
    assert links_a == links_b and any(links_a.values())
    assert a.methods["works"] == b.methods["works"]


def _duplicate_lines():
    import json
    from tests.works_helpers import GND_LINES

    def line(gnd, name):
        return json.dumps({"type": ["Work", "AuthorityResource", "MusicalWork"], "gndIdentifier": gnd,
                           "preferredName": name,
                           "firstComposer": [{"id": "https://d-nb.info/gnd/118596942", "label": "Kreisler, Fritz"}]})
    return GND_LINES + [line("990001", "Liebesleid"), line("990002", "Liebesleid")]


def _redirects_by_gnd(conn):
    return {(r["keep"], r["drop"]) for r in conn.execute(
        "select k.gnd keep, d.gnd drop from work_redirect r join work k on k.id = r.new_id"
        " join work d on d.id = r.old_id")}


def test_works_merge_a_real_duplicate_in_b3(rebuild_url, fixture_store):
    found = []
    for n, lines in ((1, _duplicate_lines()), (2, list(reversed(_duplicate_lines())))):
        schema = build_through(rebuild_url, "b3", n=n, store=fixture_store, works_lines=lines)
        with connect_build(schema, rebuild_url) as conn:
            found.append(_redirects_by_gnd(conn))
            if n == 1:
                # the incremental path applies the same plan: replan with the redirects taken away
                conn.execute("delete from work_redirect")
                pairs = plan_merges(load_anchors(conn))
                planned = {(r["keep"], r["drop"]) for r in conn.execute(
                    "select k.gnd keep, d.gnd drop from unnest(%s::bigint[], %s::bigint[]) p(k, d)"
                    " join work k on k.id = p.k join work d on d.id = p.d",
                    ([k for k, _ in pairs], [d for _, d in pairs]))}
                conn.rollback()
    assert ("990001", "990002") in found[0]      # the fixture holds a duplicate pair of its own too
    assert found[0] == planned == found[1]

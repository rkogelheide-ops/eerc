from tests.rebuild_helpers import build_through

from rebuild.compare import compare, unexplained
from rebuild.db import connect_build, create_build_schema
from rebuild.snapshot import snapshot
from rebuild.stage_b_persons import apply_rows
from tests.rebuild.known_deviations import KNOWN_DEVIATIONS


def test_persons_group_credits_as_today(rebuild_url, today_snapshot, fixture_store):
    schema = build_through(rebuild_url, "b2", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        build = snapshot(conn)
    c = compare(today_snapshot, build, kinds={"person"})
    assert not unexplained(c.deviations, KNOWN_DEVIATIONS)
    assert c.kinds["person"].member_agreement == 1.0
    assert c.links["person"]["build"] == c.links["person"]["today"]


def _persons(conn):
    return conn.execute("select id, gnd, wikidata, isni from person order by id").fetchall()


def test_conflicting_authority_ids_do_not_merge(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        conn.execute("insert into person (name, gnd) values ('A', '111'), ('B', '222')")
        conn.execute("update person set isni = '{0000000000000001}' where gnd = '222'")
        result = apply_rows(conn, [{"wikidata": "Q1", "gnd": "111", "isni": ["0000000000000001"]}])
        persons = _persons(conn)
        conflicts = conn.execute("select reason from person_conflict").fetchall()
    assert len(persons) == 2 and result["conflicts"] == 1 and "GND" in conflicts[0]["reason"]
    assert all(p["wikidata"] is None for p in persons)


def test_an_equal_wikidata_id_merges_persons_and_fills_ids(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        conn.execute("insert into person (name, gnd) values ('A', '111')")
        conn.execute("insert into person (name, discogs) values ('A d', '9')")
        result = apply_rows(conn, [{"wikidata": "Q1", "gnd": "111", "discogs": "9", "birth": "1873"}])
        persons = conn.execute("select id, gnd, discogs, wikidata, birth_text from person").fetchall()
    assert result["merged"] == 1 and len(persons) == 1
    assert persons[0] | {"id": 0} == {"id": 0, "gnd": "111", "discogs": "9", "wikidata": "Q1", "birth_text": "1873"}


def test_name_links_plan_on_fresh_statistics(rebuild_url, fixture_store, monkeypatch):
    """B2 rewrites mention_person before the name links; their context query needs fresh statistics
    (S1 and S2 5 % build 6: one context query ran 67 min / 22+ min instead of seconds)."""
    import rebuild.stage_b_persons as b2
    schema = build_through(rebuild_url, "b1")
    stale = {}

    def check(conn, *args, **kwargs):
        conn.execute("select pg_stat_force_next_flush()")
        conn.commit()
        conn.execute("select pg_stat_clear_snapshot()")
        stale.update({r["relname"]: r["n_mod_since_analyze"] for r in conn.execute(
            "select relname, n_mod_since_analyze from pg_stat_user_tables"
            " where schemaname = current_schema() and relname in ('mention_person', 'person', 'mention')")})
        return {}

    monkeypatch.setattr(b2, "link_by_name", check)
    with connect_build(schema, rebuild_url) as conn:
        b2.run_persons(conn, fixture_store)
    assert stale and set(stale.values()) == {0}, stale

"""Stable public IDs: the registry in core, the build marker, the sequences and step ids."""

from rebuild.db import connect_build, create_build_schema, swap
from rebuild.ids import KINDS, public_ids_sql
from tests.rebuild_helpers import build_through


def _one(url, sql, params=()):
    with connect_build("public", url) as conn:
        return conn.execute(sql, params).fetchall()


def test_a_new_build_schema_knows_its_build(rebuild_url):
    create_build_schema(rebuild_url, 3, "s1")
    assert [tuple(r.values()) for r in _one(rebuild_url, "select scope, build from build_3.build_info")] == [("s1", 3)]


def test_first_build_without_live_starts_counters_at_one(rebuild_url):
    create_build_schema(rebuild_url, 1)
    counters = {r["kind"]: r["next_id"] for r in _one(rebuild_url, "select kind, next_id from core.id_counter")}
    assert counters == {k: 1 for k in KINDS}
    assert _one(rebuild_url, "select * from core.id_registry") == []


def test_first_registration_keeps_the_live_ids(rebuild_url, fixture_store):
    build_through(rebuild_url, "b5", n=1, store=fixture_store)
    swap(rebuild_url, "build_1")
    create_build_schema(rebuild_url, 2)
    live = {r["id"] for r in _one(rebuild_url, public_ids_sql("disc", "live"))}
    registered = {r["id"] for r in _one(rebuild_url,
                                        "select id from core.id_registry where scope = 'all' and kind = 'disc'")}
    assert live and registered == live
    assert _one(rebuild_url, "select build from core.id_state where scope = 'all'")[0]["build"] == 1
    top = _one(rebuild_url, "select max(id) m from live.disc")[0]["m"]
    assert _one(rebuild_url, "select nextval('build_2.disc_id_seq') n")[0]["n"] > top


def test_a_live_schema_without_build_info_counts_as_full_build_0(rebuild_url, fixture_store):
    build_through(rebuild_url, "b5", n=1, store=fixture_store)
    swap(rebuild_url, "build_1")
    with connect_build("public", rebuild_url) as conn:
        conn.execute("drop table live.build_info")
        conn.commit()
    create_build_schema(rebuild_url, 2)
    builds = {r["first_build"] for r in _one(rebuild_url, "select distinct first_build from core.id_registry")}
    assert builds == {0}


def test_a_sample_scope_does_not_register_a_full_live(rebuild_url, fixture_store):
    build_through(rebuild_url, "b5", n=1, store=fixture_store)
    swap(rebuild_url, "build_1")
    create_build_schema(rebuild_url, 2, "s1")
    assert _one(rebuild_url, "select * from core.id_registry where scope = 's1'") == []

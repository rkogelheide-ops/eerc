from tests.rebuild_helpers import IMPORTERS, fixture_sources

from rebuild.db import connect_build, create_build_schema
from rebuild.keys import MENTION_N_SQL, RECORD_KEY_SQL
from rebuild.snapshot import snapshot
from rebuild.stage_a import TABLES, create_deferred_indexes, run_stage_a

MATRIX_KEY_SQL = (
    f"select {RECORD_KEY_SQL} || '#' || {MENTION_N_SQL} mk, rc.matrix_key from mention m"
    " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
    " left join recording rc on rc.id = coalesce(m.own_recording_id, m.recording_id)")


def test_stage_a_writes_the_same_records_mentions_and_credits_as_todays_import(rebuild_url, today_snapshot):
    schema = create_build_schema(rebuild_url, 1)
    counts = run_stage_a(rebuild_url, schema, fixture_sources(), workers=2)
    with connect_build(schema, rebuild_url) as conn:
        build = snapshot(conn)
    assert counts["source_record"] == len(today_snapshot.groups["disc"])
    assert set(build.groups["disc"]) == set(today_snapshot.groups["disc"])
    assert set(build.groups["recording"]) == set(today_snapshot.groups["recording"])
    assert set(build.groups["person"]) == set(today_snapshot.groups["person"])


def test_stage_a_gives_every_mention_todays_matrix_key(rebuild_url, today_conn):
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, fixture_sources(), workers=1)
    with connect_build(schema, rebuild_url) as conn:
        build = {r["mk"]: r["matrix_key"] for r in conn.execute(MATRIX_KEY_SQL)}
    today = {r["mk"]: r["matrix_key"] for r in today_conn.execute(MATRIX_KEY_SQL)}
    assert build == today and any(today.values())


INDEXES_SQL = "select indexname, tablename, indexdef from pg_indexes where schemaname = %s"


def test_stage_a_restores_indexes_constraints_and_the_disc_trigger(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        rows = conn.execute(INDEXES_SQL, (schema,)).fetchall()
        before = {r["indexname"]: r["indexdef"] for r in rows}
        gin = {r["indexname"] for r in rows if r["tablename"] in TABLES and " USING gin " in r["indexdef"]}
    run_stage_a(rebuild_url, schema, fixture_sources(), workers=1)
    with connect_build(schema, rebuild_url) as conn:
        loaded = {r["indexname"] for r in conn.execute(INDEXES_SQL, (schema,))}
        create_deferred_indexes(conn)
        after = {r["indexname"]: r["indexdef"] for r in conn.execute(INDEXES_SQL, (schema,))}
        left = conn.execute("select to_regclass('_deferred_index') t").fetchone()["t"]
        enabled = conn.execute("select tgenabled from pg_trigger where tgname = 'source_record_disc_insert'"
                               " and tgrelid = 'source_record'::regclass").fetchone()["tgenabled"]
        next_disc = conn.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                                 " select id, 'new', '{}', '' from source limit 1 returning disc_id"
                                 ).fetchone()["disc_id"]
        top = conn.execute("select max(id) m from disc").fetchone()["m"]
    assert gin and loaded == set(before) - gin and left is None   # GIN indexes wait for the B steps
    assert after == before and enabled == "O" and next_disc == top


def test_a_record_without_mentions_gets_a_record_and_a_disc(rebuild_url):
    code, record = next((c, r) for c, recs in fixture_sources().items() for r in recs
                        if not IMPORTERS[c].derive(r.payload))
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, {code: [record]}, workers=1)
    with connect_build(schema, rebuild_url) as conn:
        row = conn.execute("select r.disc_id, (select count(*) from mention) n from source_record r").fetchone()
    assert row["disc_id"] is not None and row["n"] == 0

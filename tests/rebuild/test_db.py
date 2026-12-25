"""Rebuild database guard, build schemas, swap and build state."""

import pytest

from rebuild.db import connect_build, create_build_schema, rebuild_url as configured_url, swap
from rebuild.state import done_steps, finish_step, start_step


def schemas(url):
    with connect_build("public", url) as conn:
        return {r["nspname"] for r in conn.execute("select nspname from pg_namespace")}


@pytest.mark.parametrize("name", ["eerc_rebuild", "eerc", "catalogue_dev"])
def test_rebuild_url_refuses_other_databases(monkeypatch, name):
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", f"postgresql://u:p@db:5432/{name}")
    with pytest.raises(RuntimeError):
        configured_url()


@pytest.mark.parametrize("name", ["catalogue", "catalogue_test"])
def test_rebuild_url_accepts_the_catalogue_and_test_databases(monkeypatch, name):
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", f"postgresql://u:p@db:5432/{name}")
    assert configured_url().endswith(name)


def test_build_schema_has_todays_tables(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        tables = {r["tablename"] for r in conn.execute(
            "select tablename from pg_tables where schemaname = %s", (schema,))}
        sources = {r["code"] for r in conn.execute("select code from source")}
    assert schema == "build_1"
    assert {"source_record", "mention", "recording", "person", "work", "disc"} <= tables
    assert {"slub", "dnb", "bnf", "discogs", "sbn"} <= sources


def test_dropping_a_build_keeps_the_extensions(rebuild_url):
    create_build_schema(rebuild_url, 1)
    with connect_build("public", rebuild_url) as conn:
        conn.execute("drop schema build_1 cascade")
        conn.commit()
        assert conn.execute("select public.unaccent('é') v").fetchone()["v"] == "e"


def test_a_build_number_is_used_once(rebuild_url):
    create_build_schema(rebuild_url, 1)
    with pytest.raises(RuntimeError):
        create_build_schema(rebuild_url, 1)


def test_swap_makes_the_build_live_and_keeps_the_previous(rebuild_url):
    create_build_schema(rebuild_url, 1)
    assert swap(rebuild_url, "build_1") >= 0
    create_build_schema(rebuild_url, 2)
    swap(rebuild_url, "build_2")
    found = schemas(rebuild_url)
    assert {"live", "previous"} <= found and not {"build_1", "build_2"} & found
    with connect_build("live", rebuild_url) as conn:
        assert conn.execute("select count(*) n from source").fetchone()["n"] >= 5


def test_swap_lets_the_web_role_read_the_new_live_schema(rebuild_url):
    from catalogue.db.web_role import DEFAULT_ROLE
    with connect_build("public", rebuild_url) as conn:
        if not conn.execute("select 1 from pg_roles where rolname = %s", (DEFAULT_ROLE,)).fetchone():
            conn.execute(f'create role "{DEFAULT_ROLE}" login')
            conn.commit()
    create_build_schema(rebuild_url, 1)
    swap(rebuild_url, "build_1")
    with connect_build("public", rebuild_url) as conn:
        row = conn.execute("select has_schema_privilege(%s, 'live', 'usage') u,"
                           " has_table_privilege(%s, 'live.source', 'select') s",
                           (DEFAULT_ROLE, DEFAULT_ROLE)).fetchone()
    assert row["u"] and row["s"]


def test_build_state_records_steps(rebuild_url):
    with connect_build("public", rebuild_url) as conn:
        step = start_step(conn, "stage-a", "s1")
        assert done_steps(conn, "s1") == set()
        finish_step(conn, step, rows=10, status="done")
        assert done_steps(conn, "s1") == {"stage-a"}
        row = conn.execute("select rows, db_bytes, finished_at from core.build_state where id = %s",
                           (step,)).fetchone()
    assert row["rows"] == 10 and row["db_bytes"] > 0 and row["finished_at"] is not None


def test_failed_steps_do_not_count_as_done(rebuild_url):
    with connect_build("public", rebuild_url) as conn:
        finish_step(conn, start_step(conn, "b3", "s1"), rows=0, status="failed")
        assert done_steps(conn, "s1") == set()


def test_build_sessions_run_without_parallel_workers(rebuild_url):
    # the database container has a 64 MB /dev/shm: parallel hash joins fail on large samples
    with connect_build("public", rebuild_url) as conn:
        assert conn.execute("show max_parallel_workers_per_gather").fetchone()["max_parallel_workers_per_gather"] == "0"


def test_rebuild_url_ignores_rebuild_database_url(monkeypatch):
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", "postgresql://u:p@db:5432/catalogue_test")
    monkeypatch.setenv("REBUILD_DATABASE_URL", "postgresql://u:p@db:5432/eerc_rebuild")
    assert configured_url().endswith("/catalogue_test")

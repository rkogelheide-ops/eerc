"""adopt-rebuild: the rebuild database replaces the catalogue database (scratch databases on the test server)."""

import os
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from psycopg.rows import dict_row

from rebuild.adopt import adopt
from tests.helpers import assert_test_database

SOURCE, TARGET, ROLE = "adopt_source_test", "adopt_target_test", "adopt_web_test"


def _url(database: str) -> str:
    url = os.environ.get("CATALOGUE_DATABASE_URL")
    assert_test_database(url)
    return urlunparse(urlparse(url)._replace(path=f"/{database}"))


def _admin():
    return psycopg.connect(_url("postgres"), row_factory=dict_row, autocommit=True)


def _drop_all() -> None:
    with _admin() as conn:
        for name in (SOURCE, TARGET):
            conn.execute(f'drop database if exists "{name}" with (force)')
        if conn.execute("select 1 from pg_roles where rolname = %s", (ROLE,)).fetchone():
            conn.execute(f'drop owned by "{ROLE}"')
            conn.execute(f'drop role "{ROLE}"')


def _create(name: str, live: bool = True, collation: str | None = None) -> None:
    with _admin() as conn:
        extra = f" template template0 lc_collate '{collation}' lc_ctype '{collation}'" if collation else ""
        conn.execute(f'create database "{name}"{extra}')
    with psycopg.connect(_url(name), autocommit=True) as conn:
        if live:
            conn.execute("create schema live")
            conn.execute("create table live.disc (id int)")
            conn.execute("insert into live.disc values (1)")
        else:
            conn.execute("create table old_disc (id int)")


@pytest.fixture
def scratch():
    _drop_all()
    with _admin() as conn:
        conn.execute(f'create role "{ROLE}" login')
    yield
    _drop_all()


def test_the_source_replaces_the_target_and_the_role_can_read_live(scratch):
    _create(SOURCE)
    _create(TARGET, live=False)

    done = adopt(_url("postgres"), SOURCE, TARGET, ROLE)

    assert done == {"dropped": True, "live_tables": 1, "granted": True}
    with _admin() as conn:
        names = {r["datname"] for r in conn.execute("select datname from pg_database")}
        setting = conn.execute("select s.setconfig from pg_db_role_setting s join pg_database d on d.oid = s.setdatabase"
                               " where d.datname = %s", (TARGET,)).fetchone()
    assert TARGET in names and SOURCE not in names
    assert setting["setconfig"] == ["search_path=live, public"]
    with psycopg.connect(_url(TARGET), row_factory=dict_row) as conn:
        conn.execute(f'set role "{ROLE}"')
        assert conn.execute("select id from disc").fetchall() == [{"id": 1}]   # through the search path


def test_without_a_target_the_source_is_only_renamed(scratch):
    _create(SOURCE)

    assert adopt(_url("postgres"), SOURCE, TARGET, ROLE)["dropped"] is False


def test_a_source_without_a_live_build_changes_nothing(scratch):
    _create(SOURCE, live=False)
    _create(TARGET, live=False)

    with pytest.raises(RuntimeError, match="no build is live"):
        adopt(_url("postgres"), SOURCE, TARGET, ROLE)
    with _admin() as conn:
        assert conn.execute("select count(*) n from pg_database where datname = any(%s)",
                            ([SOURCE, TARGET],)).fetchone()["n"] == 2


def test_another_collation_than_the_target_refuses(scratch):
    _create(SOURCE, collation="C")
    _create(TARGET, live=False)

    with pytest.raises(RuntimeError, match="refusing to replace"):
        adopt(_url("postgres"), SOURCE, TARGET, ROLE)

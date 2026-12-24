# The read-only database role of the website (catalogue/db/web_role.py).
#
# The website connects with this role, so a bug in the website can read the
# catalogue but never change it. The tests connect as the role and check what
# it may and may not do.

import os
import secrets
from urllib.parse import urlparse

import psycopg
import pytest
from psycopg import sql

from catalogue.db import connect
from catalogue.db import migrate
from catalogue.db.web_role import ensure_web_role

ROLE = "eerc_web_test"


def _url_as(url: str, user: str, password: str) -> str:
    parts = urlparse(url)
    host = parts.netloc.rpartition("@")[2]
    return parts._replace(netloc=f"{user}:{password}@{host}").geturl()


def _drop_role(conn, role: str) -> None:
    conn.rollback()
    if conn.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone():
        conn.execute(sql.SQL("drop owned by {}").format(sql.Identifier(role)))
        conn.execute(sql.SQL("drop role {}").format(sql.Identifier(role)))
    conn.commit()


def _admin_url() -> str:
    return os.environ["CATALOGUE_DATABASE_URL"]


@pytest.fixture
def web_role_url(catalogue_db):
    password = secrets.token_hex(16)
    ensure_web_role(catalogue_db, password, role=ROLE)
    yield _url_as(_admin_url(), ROLE, password)
    _drop_role(catalogue_db, ROLE)


def test_web_role_can_read(catalogue_db, web_role_url):
    with connect(web_role_url) as web:
        assert web.execute("select count(*) as n from source").fetchone()["n"] == 5


def test_web_role_cannot_write(catalogue_db, web_role_url):
    with connect(web_role_url) as web, pytest.raises(psycopg.errors.InsufficientPrivilege):
        web.execute("update source set licence = 'x'")


def test_web_role_cannot_create_tables(catalogue_db, web_role_url):
    with connect(web_role_url) as web, pytest.raises(psycopg.errors.InsufficientPrivilege):
        web.execute("create table web_made (id int)")


def test_web_role_reads_tables_created_later(catalogue_db, web_role_url):
    catalogue_db.execute("create table later_table (id int)")
    catalogue_db.commit()
    try:
        with connect(web_role_url) as web:
            assert web.execute("select count(*) as n from later_table").fetchone()["n"] == 0
    finally:
        catalogue_db.execute("drop table later_table")
        catalogue_db.commit()


def test_ensure_web_role_is_idempotent_and_updates_password(catalogue_db):
    try:
        ensure_web_role(catalogue_db, "first-password", role=ROLE)
        ensure_web_role(catalogue_db, "second-password", role=ROLE)
        with connect(_url_as(_admin_url(), ROLE, "second-password")) as web:
            assert web.execute("select 1 as one").fetchone()["one"] == 1
        with pytest.raises(psycopg.OperationalError):
            connect(_url_as(_admin_url(), ROLE, "first-password"))
    finally:
        _drop_role(catalogue_db, ROLE)


def test_migrate_creates_web_role_when_password_is_set(catalogue_db, monkeypatch, capsys):
    monkeypatch.setenv("CATALOGUE_WEB_DB_PASSWORD", "migrate-password")
    try:
        migrate.main()
        assert "web role ok" in capsys.readouterr().out
        with connect(_url_as(_admin_url(), "eerc_web", "migrate-password")) as web:
            assert web.execute("select count(*) as n from source").fetchone()["n"] == 5
    finally:
        _drop_role(catalogue_db, "eerc_web")


def test_migrate_job_creates_web_role_when_password_is_set(catalogue_db, monkeypatch):
    # Azure runs "python -m catalogue.jobs migrate", not catalogue.db.migrate.
    from catalogue import jobs

    monkeypatch.setenv("CATALOGUE_WEB_DB_PASSWORD", "job-password")
    try:
        assert jobs.main(["migrate"]) == 0
        with connect(_url_as(_admin_url(), "eerc_web", "job-password")) as web:
            assert web.execute("select count(*) as n from source").fetchone()["n"] == 5
    finally:
        _drop_role(catalogue_db, "eerc_web")


def test_migrate_skips_web_role_without_password(catalogue_db, monkeypatch, capsys):
    monkeypatch.delenv("CATALOGUE_WEB_DB_PASSWORD", raising=False)
    migrate.main()
    assert "web role" not in capsys.readouterr().out
    assert not catalogue_db.execute("select 1 from pg_roles where rolname = 'eerc_web'").fetchone()


def test_web_role_reads_tables_a_migration_adds_to_live(catalogue_db):
    # A migration run with search path live, public adds its table to live (#199: id_gone).
    password = secrets.token_hex(16)
    catalogue_db.execute("drop schema if exists live cascade")
    catalogue_db.execute("create schema live")
    catalogue_db.commit()
    try:
        ensure_web_role(catalogue_db, password, role=ROLE)
        catalogue_db.execute("create table live.added_later (id int)")
        catalogue_db.commit()
        with connect(_url_as(_admin_url(), ROLE, password)) as web:
            assert web.execute("select count(*) as n from live.added_later").fetchone()["n"] == 0
    finally:
        _drop_role(catalogue_db, ROLE)
        catalogue_db.execute("drop schema live cascade")
        catalogue_db.commit()


def test_web_role_password_is_sent_as_scram_verifier(catalogue_db, monkeypatch):
    # With log_min_duration_statement on (#81), a slow "alter role ... password" is logged with
    # its text: only a SCRAM verifier may be in it, never the plain password.
    sent = []
    original = catalogue_db.execute

    def spy(query, *args, **kwargs):
        sent.append(query.as_string(catalogue_db) if hasattr(query, "as_string") else str(query))
        return original(query, *args, **kwargs)

    monkeypatch.setattr(catalogue_db, "execute", spy)
    try:
        ensure_web_role(catalogue_db, "plain-secret-123", role=ROLE)
        assert not any("plain-secret-123" in s for s in sent)
        assert any("SCRAM-SHA-256$" in s for s in sent)
    finally:
        monkeypatch.undo()
        _drop_role(catalogue_db, ROLE)

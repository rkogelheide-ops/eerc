"""One-off switch of an environment to the rebuild (#195): the database eerc_rebuild becomes catalogue.

    python -m catalogue.jobs adopt-rebuild

Drops the database catalogue (the incremental import's), renames eerc_rebuild to catalogue,
makes the build's schema "live" the default search path and lets the website's read-only
role read it. Website and jobs keep their configuration: CATALOGUE_DATABASE_URL names
catalogue, which now holds the build. Terraform manages the database "catalogue" with its
encoding and collation, so the command refuses to start if eerc_rebuild differs in either
(the next deploy would otherwise replace the database). The command is removed again with
the old import chain.
"""

import logging
from urllib.parse import urlparse, urlunparse

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from catalogue.db.web_role import DEFAULT_ROLE
from rebuild.db import DATABASE

log = logging.getLogger(__name__)

TARGET = "catalogue"
SEARCH_PATH = "live, public"


def _url(url: str, database: str) -> str:
    return urlunparse(urlparse(url)._replace(path=f"/{database}"))


def _database(conn, name: str) -> dict | None:
    return conn.execute("select pg_encoding_to_char(encoding) encoding, datcollate from pg_database"
                        " where datname = %s", (name,)).fetchone()


def _live_tables(url: str) -> int:
    with psycopg.connect(url, row_factory=dict_row, connect_timeout=5) as conn:
        return conn.execute("select count(*) n from pg_tables where schemaname = 'live'").fetchone()["n"]


def adopt(url: str, source: str = DATABASE, target: str = TARGET, role: str = DEFAULT_ROLE) -> dict:
    """Replace database target by source on the server of url; returns what was done."""
    admin_url = _url(url, "postgres")
    with psycopg.connect(admin_url, row_factory=dict_row, autocommit=True, connect_timeout=5) as admin:
        new = _database(admin, source)
        if new is None:
            raise RuntimeError(f"database {source} does not exist")
        old = _database(admin, target)
        if old is not None and (old["encoding"], old["datcollate"]) != (new["encoding"], new["datcollate"]):
            raise RuntimeError(f"{source} has {new['encoding']}/{new['datcollate']}, {target} has "
                               f"{old['encoding']}/{old['datcollate']}: refusing to replace it")
        tables = _live_tables(_url(url, source))
        if not tables:
            raise RuntimeError(f"database {source} has no schema live with tables: no build is live")
        if old is not None:
            admin.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(target)))
            log.info("dropped database %s", target)
        admin.execute("select pg_terminate_backend(pid) from pg_stat_activity where datname = %s"
                      " and pid <> pg_backend_pid()", (source,))
        admin.execute(sql.SQL("alter database {} rename to {}").format(sql.Identifier(source), sql.Identifier(target)))
        admin.execute(sql.SQL("alter database {} set search_path = " + SEARCH_PATH).format(sql.Identifier(target)))
        log.info("renamed %s to %s (search_path %s)", source, target, SEARCH_PATH)
        has_role = admin.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone() is not None
    if has_role:
        ident = sql.Identifier(role)
        with psycopg.connect(_url(url, target), autocommit=True, connect_timeout=5) as conn:
            conn.execute(sql.SQL("grant connect on database {} to {}").format(sql.Identifier(target), ident))
            conn.execute(sql.SQL("grant usage on schema live to {}").format(ident))
            conn.execute(sql.SQL("grant select on all tables in schema live to {}").format(ident))
        log.info("granted %s read access to schema live", role)
    return {"dropped": old is not None, "live_tables": tables, "granted": has_role}


def run_job(_args) -> None:
    from catalogue.db import database_url

    log.info("adopt-rebuild: %s", adopt(database_url()))

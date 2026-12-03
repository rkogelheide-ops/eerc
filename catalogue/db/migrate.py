"""Create the catalogue database if needed and apply numbered SQL migrations.

Usage: python -m catalogue.db.migrate   (uses CATALOGUE_DATABASE_URL)
"""

import re
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
from psycopg import sql

from catalogue.db import connect, database_url
from catalogue.db.web_role import ensure_web_role_from_env

MIGRATIONS = Path(__file__).parent / "migrations"
NAME = re.compile(r"^\d{3}_.+\.sql$")


def ensure_database(url: str) -> bool:
    """Create the database named in url if it does not exist. True if created."""
    parts = urlparse(url)
    name = parts.path.lstrip("/")
    admin_url = urlunparse(parts._replace(path="/postgres"))
    with psycopg.connect(admin_url, autocommit=True, connect_timeout=5) as admin:
        exists = admin.execute("select 1 from pg_database where datname = %s", (name,)).fetchone()
        if exists:
            return False
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        return True


def apply_migrations(conn) -> list[str]:
    """Apply every migration file not yet recorded, in name order, one transaction each."""
    conn.execute(
        "create table if not exists schema_migrations ("
        " filename text primary key, applied_at timestamptz not null default now())"
    )
    conn.commit()
    done = {r["filename"] for r in conn.execute("select filename from schema_migrations")}
    # End the transaction the select opened: otherwise each conn.transaction()
    # below is only a savepoint inside it, and a later rollback (the pipeline
    # lock rolls back on exit) undoes every migration "applied" here.
    conn.commit()
    applied = []
    for path in sorted(p for p in MIGRATIONS.iterdir() if NAME.match(p.name)):
        if path.name in done:
            continue
        with conn.transaction():
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute("insert into schema_migrations (filename) values (%s)", (path.name,))
        applied.append(path.name)
    return applied


def main() -> None:
    url = database_url()
    ensure_database(url)
    with connect(url) as conn:
        for name in apply_migrations(conn):
            print(name)
        # Only where the website has its own role (Azure, see infra/environment).
        if ensure_web_role_from_env(conn):
            print("web role ok")


if __name__ == "__main__":
    main()

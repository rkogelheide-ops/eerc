"""The website's read-only database role.

The website only reads the catalogue, so it connects with a role that may do
nothing else: log in, see schema public and select from its tables. A bug or
an injection in the website can then read data that is public anyway, but
never change or delete it. The pipeline jobs keep the admin user.

The migrate step calls ensure_web_role_from_env on every run (both
catalogue.db.migrate and the Azure job "python -m catalogue.jobs migrate"),
so the role exists in every environment where CATALOGUE_WEB_DB_PASSWORD is set
and its password follows the Key Vault secret. This is not a migration file:
the password differs per environment and must never be written into Git.
"""

import os

from psycopg import sql

DEFAULT_ROLE = "eerc_web"
PASSWORD_VAR = "CATALOGUE_WEB_DB_PASSWORD"


def ensure_web_role(conn, password: str, role: str = DEFAULT_ROLE) -> None:
    """Create role (or set its password), give it read access to schema public, commit."""
    ident = sql.Identifier(role)
    exists = conn.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone()
    # DDL takes no bind parameters, hence sql.Literal. The literal is a SCRAM verifier computed
    # here, not the password: the server logs slow statements with their text (#81), and the
    # plain password must never reach a log.
    verifier = conn.pgconn.encrypt_password(password.encode(), role.encode(), b"scram-sha-256").decode()
    verb = sql.SQL("alter role") if exists else sql.SQL("create role")
    conn.execute(sql.SQL("{} {} login password {}").format(verb, ident, sql.Literal(verifier)))
    database = conn.execute("select current_database() as name").fetchone()["name"]
    conn.execute(sql.SQL("grant connect on database {} to {}").format(sql.Identifier(database), ident))
    conn.execute(sql.SQL("grant usage on schema public to {}").format(ident))
    conn.execute(sql.SQL("grant select on all tables in schema public to {}").format(ident))
    # Tables that later migrations create (as the connected admin user) are
    # readable too, without another grant.
    conn.execute(sql.SQL("alter default privileges in schema public grant select on tables to {}").format(ident))
    # The catalogue's tables live in schema live (rebuild/db.py, swap); a migration run with
    # search path live, public adds its new tables there (#199: id_gone).
    if conn.execute("select 1 from pg_namespace where nspname = 'live'").fetchone():
        conn.execute(sql.SQL("grant usage on schema live to {}").format(ident))
        conn.execute(sql.SQL("grant select on all tables in schema live to {}").format(ident))
        conn.execute(sql.SQL("alter default privileges in schema live grant select on tables to {}").format(ident))
    # Commit here, not in a conn.transaction() block: inside a caller's open
    # transaction that block is only a savepoint, and the pipeline lock rolls
    # back on exit (see apply_migrations).
    conn.commit()


def ensure_web_role_from_env(conn) -> bool:
    """ensure_web_role with the password from CATALOGUE_WEB_DB_PASSWORD; False if unset."""
    password = os.environ.get(PASSWORD_VAR)
    if not password:
        return False
    ensure_web_role(conn, password)
    return True

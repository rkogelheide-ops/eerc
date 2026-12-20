"""Stable public IDs across builds (#199, docs/superpowers/specs/2026-12-20-stable-ids-design.md).

Schema core keeps one registry per scope ("all" for full builds, the sample's name otherwise):

    core.id_registry  every public ID handed out: active (last_build = the scope's id_state),
                      redirected (redirect_to) or gone
    core.id_counter   the high-water mark per kind; no number below it is handed out again
    core.id_state     the build the registry reflects (the scope's last build swapped live)
    core.id_plan      the registry changes of a build not swapped yet

Every build schema has a one-row table build_info (scope, build); a live schema from before
this change has none and counts as full build 0.
"""

KINDS = ("disc", "recording", "person", "work")
REDIRECT = {kind: f"{kind}_redirect" for kind in KINDS}

REGISTRY_DDL = (
    "create schema if not exists core;"
    " create table if not exists core.id_registry (scope text not null, kind text not null, id bigint not null,"
    "  first_build int not null, last_build int not null, redirect_to bigint, primary key (scope, kind, id));"
    " create table if not exists core.id_counter (scope text not null, kind text not null,"
    "  next_id bigint not null, primary key (scope, kind));"
    " create table if not exists core.id_state (scope text primary key, build int not null);"
    " create table if not exists core.id_plan (scope text not null, build int not null, kind text not null,"
    "  id bigint not null, action text not null, redirect_to bigint)"
)


def ensure_registry(conn) -> None:
    conn.execute(REGISTRY_DDL)


def _exists(conn, name: str) -> bool:
    return conn.execute("select to_regclass(%s) is not null e", (name,)).fetchone()["e"]


def schema_build(conn, schema: str) -> tuple[str, int] | None:
    """(scope, build) of a schema from its build_info; None without one."""
    if not _exists(conn, f'"{schema}".build_info'):
        return None
    row = conn.execute(f'select scope, build from "{schema}".build_info').fetchone()
    return row["scope"], row["build"]


def live_build(conn) -> tuple[str, int] | None:
    """(scope, build) of the live schema; ("all", 0) for one from before build_info; None without live."""
    if conn.execute("select 1 from pg_namespace where nspname = 'live'").fetchone() is None:
        return None
    return schema_build(conn, "live") or ("all", 0)


def public_ids_sql(kind: str, schema: str) -> str:
    """The IDs of the kind's public groups in schema: every row that is no redirect's old_id."""
    return (f'select t.id from "{schema}".{kind} t where not exists'
            f' (select 1 from "{schema}".{REDIRECT[kind]} r where r.old_id = t.id)')


def seed_registry(conn, scope: str) -> dict[str, int]:
    """First registration: an empty scope registers the public IDs of a live schema of the same
    scope. Then the counters are raised above every registered and live ID. Idempotent."""
    ensure_registry(conn)
    live = live_build(conn)
    same = live is not None and live[0] == scope
    empty = conn.execute("select not exists (select 1 from core.id_registry where scope = %s) e",
                         (scope,)).fetchone()["e"]
    registered = {kind: 0 for kind in KINDS}
    if empty and same:
        for kind in KINDS:
            registered[kind] = conn.execute(
                "insert into core.id_registry (scope, kind, id, first_build, last_build)"
                f" select %s, %s, id, %s, %s from ({public_ids_sql(kind, 'live')}) p",
                (scope, kind, live[1], live[1])).rowcount
        conn.execute("insert into core.id_state (scope, build) values (%s, %s)"
                     " on conflict (scope) do update set build = excluded.build", (scope, live[1]))
    for kind in KINDS:
        top = conn.execute("select coalesce(max(id), 0) m from core.id_registry where scope = %s and kind = %s",
                           (scope, kind)).fetchone()["m"]
        if same:
            top = max(top, conn.execute(f"select coalesce(max(id), 0) m from live.{kind}").fetchone()["m"])
        conn.execute("insert into core.id_counter (scope, kind, next_id) values (%s, %s, %s)"
                     " on conflict (scope, kind) do update"
                     " set next_id = greatest(core.id_counter.next_id, excluded.next_id)", (scope, kind, top + 1))
    return registered


def next_ids(conn, scope: str) -> dict[str, int]:
    return {r["kind"]: r["next_id"] for r in conn.execute(
        "select kind, next_id from core.id_counter where scope = %s", (scope,))}


def start_sequences(conn, schema: str, scope: str) -> None:
    """Let the schema's ID sequences start at the scope's high-water marks."""
    for kind, next_id in next_ids(conn, scope).items():
        conn.execute("select setval(pg_get_serial_sequence(%s, 'id'), %s, false)", (f'"{schema}".{kind}', next_id))

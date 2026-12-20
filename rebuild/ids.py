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


# --- step ids ---------------------------------------------------------------------------

import logging  # noqa: E402

from catalogue.progress import Progress  # noqa: E402
from rebuild.ids_match import Assignment, Pair, assign, combine  # noqa: E402
from rebuild.keys import MENTION_N_SQL, RECORD_KEY_SQL  # noqa: E402

log = logging.getLogger(__name__)

PERSON_ID_COLUMNS = ("gnd", "wikidata", "bnf", "discogs", "sbn", "viaf", "musicbrainz")
# Columns holding IDs of a kind without a foreign key (beyond the redirect tables' old_id).
EXTRA_COLUMNS = {
    "person": [("person_conflict", "person_ids", True)],
    "recording": [("link_decision", "recording_id", False)],
    "work": [("work_link_decision", "work_id", False), ("work_recheck", "work_ids", True)],
    "disc": [],
}


def _members_sql(kind: str, schema: str) -> str:
    """(k, grp): every member of the kind's groups in schema, by natural key."""
    rec = (f'select r.id rid, {RECORD_KEY_SQL} rk, r.disc_id from "{schema}".source_record r'
           f' join "{schema}".source s on s.id = r.source_id')
    if kind == "disc":
        return f"select rk k, disc_id grp from ({rec}) rec"
    men = (f"select m.id, m.recording_id, rec.rk || '#' || {MENTION_N_SQL} mk"
           f' from "{schema}".mention m join ({rec}) rec on rec.rid = m.source_record_id')
    if kind == "recording":
        return f"select mk k, recording_id grp from ({men}) men where recording_id is not null"
    if kind == "work":
        return (f"select men.mk k, mw.work_id grp from \"{schema}\".mention_work mw join ({men}) men"
                " on men.id = mw.mention_id where mw.status <> 'rejected'")
    return (f"select men.mk || '/' || mp.position k, mp.person_id grp from \"{schema}\".mention_person mp"
            f" join ({men}) men on men.id = mp.mention_id where mp.person_id is not null")


def _anchor_sql(kind: str, schema: str) -> str | None:
    """(grp, a): the anchors of the kind's groups in schema; None for discs."""
    if kind == "recording":
        return f'select id grp, matrix_key a from "{schema}".recording'
    if kind == "work":
        return f"select id grp, coalesce('gnd:' || gnd, 'key:' || work_key) a from \"{schema}\".work"
    if kind == "person":
        parts = [f"select id grp, '{c}:' || {c} a from \"{schema}\".person where {c} is not null"
                 for c in PERSON_ID_COLUMNS]
        parts.append(f"select id grp, 'isni:' || unnest(isni) a from \"{schema}\".person")
        return " union all ".join(parts)
    return None


def old_ids(conn, kind: str, scope: str) -> list[int]:
    """The IDs a build carries over: the scope's active registry IDs and the registered public IDs of live."""
    return [r["id"] for r in conn.execute(
        "select id from core.id_registry g where scope = %s and kind = %s and (last_build ="
        " (select build from core.id_state where scope = %s) and redirect_to is null"
        f" or id in ({public_ids_sql(kind, 'live')}))", (scope, kind, scope))]


def member_pairs(conn, kind: str, scope: str) -> tuple[list[Pair], dict[int, int], dict[int, int]]:
    """Pairs (old ID in live, new public group in the build) with shared members, and member counts."""
    schema = conn.execute("select current_schema() s").fetchone()["s"]
    conn.execute("drop table if exists _ids_old, _ids_new")
    conn.execute("create temporary table _ids_old (id bigint primary key) on commit drop")
    conn.execute("insert into _ids_old select unnest(%s::bigint[])", (old_ids(conn, kind, scope),))
    conn.execute(f"create temporary table _ids_mold on commit drop as select m.k, m.grp from"
                 f" ({_members_sql(kind, 'live')}) m join _ids_old o on o.id = m.grp")
    conn.execute(f"create temporary table _ids_mnew on commit drop as select m.k, m.grp from"
                 f" ({_members_sql(kind, schema)}) m join ({public_ids_sql(kind, schema)}) p on p.id = m.grp")
    pairs = [Pair(r["old"], r["new"], False, r["shared"]) for r in conn.execute(
        "select o.grp old, n.grp new, count(*) shared from _ids_mold o join _ids_mnew n using (k) group by 1, 2")]
    old_size = {r["grp"]: r["n"] for r in conn.execute("select grp, count(*) n from _ids_mold group by 1")}
    new_size = {r["grp"]: r["n"] for r in conn.execute("select grp, count(*) n from _ids_mnew group by 1")}
    conn.execute("drop table _ids_mold, _ids_mnew")
    return pairs, old_size, new_size


def anchor_pairs(conn, kind: str, scope: str) -> list[Pair]:
    """Pairs (old ID in live, new public group) that share an anchor."""
    schema = conn.execute("select current_schema() s").fetchone()["s"]
    old_sql, new_sql = _anchor_sql(kind, "live"), _anchor_sql(kind, schema)
    if old_sql is None:
        return []
    return [Pair(r["old"], r["new"], True, 0) for r in conn.execute(
        f"select distinct o.grp old, n.grp new from ({old_sql}) o join _ids_old i on i.id = o.grp"
        f" join ({new_sql}) n on n.a = o.a join ({public_ids_sql(kind, schema)}) p on p.id = n.grp")]


def _foreign_keys(conn, kind: str) -> list[dict]:
    """The foreign keys in the current schema that point at the kind's table (single columns)."""
    return conn.execute(
        "select c.conname, c.conrelid::regclass::text tbl, a.attname col, pg_get_constraintdef(c.oid) def"
        " from pg_constraint c join pg_attribute a on a.attrelid = c.conrelid and a.attnum = c.conkey[1]"
        " where c.contype = 'f' and c.confrelid = to_regclass(%s)", (kind,)).fetchall()


def renumber(conn, kind: str, mapping: dict[int, int]) -> int:
    """Give the build's groups their registry IDs (build ID -> registry ID); returns rows updated.

    Every registry ID lies below the build's sequence start, so no update collides."""
    mapping = {b: r for b, r in mapping.items() if b != r}
    if not mapping:
        return 0
    conn.execute("drop table if exists _ids_map")
    conn.execute("create temporary table _ids_map (b bigint primary key, r bigint not null) on commit drop")
    with conn.cursor().copy("copy _ids_map (b, r) from stdin") as copy:
        for b, r in mapping.items():
            copy.write_row((b, r))
    conn.execute("analyze _ids_map")
    keys = _foreign_keys(conn, kind)
    for fk in keys:
        conn.execute(f'alter table {fk["tbl"]} drop constraint "{fk["conname"]}"')
    rows = conn.execute(f"update {kind} t set id = m.r from _ids_map m where t.id = m.b").rowcount
    columns = [(fk["tbl"], fk["col"], False) for fk in keys]
    columns += [(REDIRECT[kind], "old_id", False)] + EXTRA_COLUMNS[kind]
    for table, column, is_array in columns:
        if is_array:
            rows += conn.execute(
                f"update {table} t set {column} = (select array_agg(coalesce(m.r, u.x) order by u.n)"
                f" from unnest(t.{column}) with ordinality u(x, n) left join _ids_map m on m.b = u.x)"
                f" where exists (select 1 from unnest(t.{column}) x join _ids_map m on m.b = x)").rowcount
        else:
            rows += conn.execute(f"update {table} t set {column} = m.r from _ids_map m"
                                 f" where t.{column} = m.b").rowcount
    for fk in keys:
        conn.execute(f'alter table {fk["tbl"]} add constraint "{fk["conname"]}" {fk["def"]}')
    return rows


def _resolve(start: int, redirects: dict[int, int], active: set[int]) -> int | None:
    """Follow redirects from start to an active ID; None for a dead end or a cycle."""
    seen, current = set(), start
    while current not in active:
        if current in seen or current not in redirects:
            return None
        seen.add(current)
        current = redirects[current]
    return current


def _carry_kind(conn, kind: str, scope: str, build: int, matching: bool) -> dict:
    schema = conn.execute("select current_schema() s").fetchone()["s"]
    if matching:
        olds = old_ids(conn, kind, scope)
        pairs, old_size, new_size = member_pairs(conn, kind, scope)
        pairs = combine(pairs + anchor_pairs(conn, kind, scope))
    else:
        olds, pairs, old_size, new_size = [], [], {}, {}
    a: Assignment = assign(pairs, olds, old_size, new_size)
    # A rerun (crash after the step's commit, then --resume) starts from its own rows again:
    # the redirects of registry IDs and the gone IDs are all this step's.
    conn.execute("delete from id_gone where kind = %s", (kind,))
    conn.execute(f"delete from {REDIRECT[kind]} where old_id in"
                 " (select id from core.id_registry where scope = %s and kind = %s)", (scope, kind))
    renumber(conn, kind, a.carried)
    public = {r["id"] for r in conn.execute(public_ids_sql(kind, schema))}
    new_ids = public - set(a.carried.values())
    # this build's redirects, then the registry's earlier ones, every chain resolved to a group
    redirects = {old: a.final_id(new) for old, new in a.redirects.items()}
    earlier = {r["id"]: r["redirect_to"] for r in conn.execute(
        "select id, redirect_to from core.id_registry where scope = %s and kind = %s and redirect_to is not null"
        " and not (id = any(%s))", (scope, kind, list(a.carried.values())))}
    chains = {**earlier, **redirects}
    resolved = {old: _resolve(old, chains, public) for old in chains}
    rows = [(old, target) for old, target in sorted(resolved.items()) if target is not None]
    conn.execute(f"insert into {REDIRECT[kind]} (old_id, new_id) select * from unnest(%s::bigint[], %s::bigint[])",
                 ([o for o, _ in rows], [t for _, t in rows]))
    # gone: every ID of the scope so far that is neither a group nor redirected to one now
    registered = {r["id"] for r in conn.execute("select id from core.id_registry where scope = %s and kind = %s",
                                                (scope, kind))}
    gone_ids = (registered | set(olds)) - public - {old for old, target in resolved.items() if target is not None}
    conn.execute("insert into id_gone (kind, id) select %s, unnest(%s::bigint[])", (kind, sorted(gone_ids)))
    plan = ([(i, "carry", None) for i in a.carried.values()] + [(i, "new", None) for i in sorted(new_ids)]
            + [(old, "redirect", target) for old, target in sorted(redirects.items())])
    with conn.cursor().copy("copy core.id_plan (scope, build, kind, id, action, redirect_to) from stdin") as copy:
        for ident, action, target in plan:
            copy.write_row((scope, build, kind, ident, action, target))
    top = conn.execute(f"select coalesce(max(id), 0) m from {kind}").fetchone()["m"]
    conn.execute("update core.id_counter set next_id = greatest(next_id, %s) where scope = %s and kind = %s",
                 (top + 1, scope, kind))
    carried = len(a.carried)
    return {"groups": len(public), "by_anchor": len(a.by_anchor), "by_members": carried - len(a.by_anchor),
            "new": len(new_ids), "redirected": len(a.redirects), "gone": len(a.gone),
            "carry_over": round(carried / len(olds), 4) if olds else 1.0}


def run_ids(conn, scope: str, build: int) -> dict:
    """Step ids: carry the public IDs of live over to the build on the connection's search_path."""
    schema = conn.execute("select current_schema() s").fetchone()["s"]
    if schema_build(conn, schema) is None:
        raise RuntimeError(f"{schema} was created before the ID registry (no build_info): start a new build number")
    ensure_registry(conn)
    live = live_build(conn)
    if scope == "all" and live is not None and live[0] != "all" and conn.execute(
            "select exists (select 1 from core.id_registry where scope = 'all') e").fetchone()["e"]:
        # the full catalogue's IDs would all look gone; with none registered yet there is nothing to lose
        raise RuntimeError(f"live is a build of sample {live[0]!r}: swap a full build back first")
    matching = live is not None and live[0] == scope
    state = conn.execute("select build from core.id_state where scope = %s", (scope,)).fetchone()
    if matching and state is not None and state["build"] != live[1]:
        log.warning("ids: live is build %s but the registry reflects build %s (rolled back?); matching against live",
                    live[1], state["build"])
    conn.execute("delete from core.id_plan where scope = %s and build = %s", (scope, build))
    result, progress = {}, Progress("ids", len(KINDS), logger=log)
    for kind in KINDS:
        result[kind] = _carry_kind(conn, kind, scope, build, matching)
        log.info("ids %s: %s", kind, result[kind])
        progress.advance()
    result["groups"] = sum(r["groups"] for r in result.values() if isinstance(r, dict))
    return result


def apply_plan(conn, scope: str, build: int) -> int:
    """Make a build's registry plan the registry (called by the swap, in its transaction); returns rows changed."""
    ensure_registry(conn)
    changed = conn.execute(
        "update core.id_registry g set last_build = p.build, redirect_to = null from core.id_plan p"
        " where p.scope = %s and p.build = %s and p.action = 'carry'"
        " and g.scope = p.scope and g.kind = p.kind and g.id = p.id", (scope, build)).rowcount
    changed += conn.execute(
        "insert into core.id_registry (scope, kind, id, first_build, last_build)"
        " select scope, kind, id, build, build from core.id_plan where scope = %s and build = %s and action = 'new'"
        " on conflict (scope, kind, id) do update set last_build = excluded.last_build, redirect_to = null",
        (scope, build)).rowcount
    changed += conn.execute(
        "update core.id_registry g set redirect_to = p.redirect_to from core.id_plan p"
        " where p.scope = %s and p.build = %s and p.action = 'redirect'"
        " and g.scope = p.scope and g.kind = p.kind and g.id = p.id", (scope, build)).rowcount
    conn.execute("insert into core.id_state (scope, build) values (%s, %s)"
                 " on conflict (scope) do update set build = excluded.build", (scope, build))
    # older plans are void now; a newer build's plan stays for its own swap
    conn.execute("delete from core.id_plan where scope = %s and build <= %s", (scope, build))
    return changed

"""Snapshots: which records, mentions and credits a catalogue groups together, by natural key.

A snapshot reads the schema on the connection's search_path (today's catalogue, a frozen
baseline or a build) and keeps, per kind, member -> the ids of its groups:

    disc           record  -> {disc}
    recording      mention -> {recording}          after cross-label merges (mention.recording_id)
    recording_own  mention -> {own recording}      before them (coalesce(own_recording_id, recording_id))
    works          mention -> {work, ...}          links that are not rejected, through work_redirect
    person         credit  -> {person}

An empty set means "not linked". methods holds the link method(s) per member, anchors the
natural anchor of every group id (recording: matrix key; person: authority IDs; work: GND ID
or work key; disc: its member records), for the ID carry-over. Withdrawn records and records of unpublished sources are left out,
as on the website.
"""

from dataclasses import dataclass, field

from rebuild.keys import MENTION_N_SQL, RECORD_KEY_SQL

KINDS = ("disc", "recording", "recording_own", "works", "person")
ANCHOR_KINDS = ("disc", "recording", "works", "person")


@dataclass
class Snapshot:
    groups: dict[str, dict[str, frozenset[int]]] = field(default_factory=dict)
    methods: dict[str, dict[str, frozenset[str]]] = field(default_factory=dict)
    anchors: dict[str, dict[int, str]] = field(default_factory=dict)


def _records_cte(restricted: bool) -> str:
    where = " and k.key is not null" if restricted else ""
    join = " left join _snap_keys k on k.key = " + RECORD_KEY_SQL if restricted else ""
    return (f"rec as (select r.id, {RECORD_KEY_SQL} k, r.disc_id from source_record r"
            f" join source s on s.id = r.source_id{join} where r.withdrawn_at is null and s.publishable{where}),"
            f" men as (select m.id, rec.k || '#' || {MENTION_N_SQL} mk, m.recording_id,"
            "  coalesce(m.own_recording_id, m.recording_id) own_id, m.link_status, m.link_method"
            "  from mention m join rec on rec.id = m.source_record_id)")


QUERIES = {
    "disc": "select rec.k member, rec.disc_id grp, null method from rec",
    "recording": "select mk member, recording_id grp, link_status || '/' || coalesce(link_method, '') method from men",
    "recording_own": "select mk member, own_id grp, null method from men",
    "works": ("select men.mk member, coalesce((select rd.new_id from work_redirect rd where rd.old_id = mw.work_id),"
              " mw.work_id) grp, mw.method from men left join mention_work mw on mw.mention_id = men.id"
              " and mw.status <> 'rejected'"),
    "person": ("select men.mk || '/' || mp.position member, mp.person_id grp, mp.link_method method"
               " from men join mention_person mp on mp.mention_id = men.id"),
}

ANCHOR_QUERIES = {
    "recording": "select id, matrix_key anchor from recording where id = any(%s)",
    "person": ("select id, concat_ws('|', 'gnd:' || gnd, 'wikidata:' || wikidata, 'bnf:' || bnf,"
               " 'discogs:' || discogs, 'sbn:' || sbn, 'viaf:' || viaf,"
               " 'isni:' || nullif(array_to_string(isni, ','), '')) anchor from person where id = any(%s)"),
    "works": "select id, coalesce('gnd:' || gnd, 'key:' || work_key, 'id:' || id) anchor from work where id = any(%s)",
}


def snapshot(conn, records: set[str] | None = None) -> Snapshot:
    """The snapshot of the schema on the connection's search_path, optionally only these records."""
    restricted = records is not None
    if restricted:
        conn.execute("create temporary table if not exists _snap_keys (key text primary key)")
        conn.execute("truncate _snap_keys")
        with conn.cursor().copy("copy _snap_keys (key) from stdin") as copy:
            for key in records:
                copy.write_row((key,))
    snap = Snapshot()
    cte = "with " + _records_cte(restricted) + " "
    for kind, query in QUERIES.items():
        groups: dict[str, set[int]] = {}
        methods: dict[str, set[str]] = {}
        for row in conn.execute(cte + query):
            groups.setdefault(row["member"], set())
            methods.setdefault(row["member"], set())
            if row["grp"] is not None:
                groups[row["member"]].add(row["grp"])
                if row["method"]:
                    methods[row["member"]].add(row["method"])
        snap.groups[kind] = {m: frozenset(g) for m, g in groups.items()}
        snap.methods[kind] = {m: frozenset(v) for m, v in methods.items()}
    snap.anchors = _anchors(conn, snap)
    conn.rollback()     # read only; ends the transaction (and empties nothing: the temp table stays)
    return snap


def _anchors(conn, snap: Snapshot) -> dict[str, dict[int, str]]:
    out: dict[str, dict[int, str]] = {}
    for kind, query in ANCHOR_QUERIES.items():
        ids = sorted({g for groups in snap.groups[kind].values() for g in groups})
        out[kind] = {r["id"]: r["anchor"] for r in conn.execute(query, (ids,))}
    members: dict[int, list[str]] = {}
    for record, discs in snap.groups["disc"].items():
        for disc in discs:
            members.setdefault(disc, []).append(record)
    out["disc"] = {disc: ",".join(sorted(recs)) for disc, recs in members.items()}
    return out


CORE_DDL = (
    "create schema if not exists core;"
    " create table if not exists core.snapshot_member (name text not null, kind text not null,"
    "  member text not null, grp bigint, method text);"
    " create table if not exists core.snapshot_anchor (name text not null, kind text not null,"
    "  id bigint not null, anchor text not null)"
)


def save_snapshot(conn, name: str, snap: Snapshot) -> None:
    """Store the snapshot under name in schema core (replacing one of the same name)."""
    conn.execute(CORE_DDL)
    conn.execute("delete from core.snapshot_member where name = %s", (name,))
    conn.execute("delete from core.snapshot_anchor where name = %s", (name,))
    with conn.cursor().copy("copy core.snapshot_member (name, kind, member, grp, method) from stdin") as copy:
        for kind, groups in snap.groups.items():
            for member, ids in groups.items():
                methods = sorted(snap.methods.get(kind, {}).get(member, ()))
                if not ids:
                    copy.write_row((name, kind, member, None, None))
                for i, grp in enumerate(sorted(ids)):
                    # methods travel with the first row; the set is rebuilt on load
                    copy.write_row((name, kind, member, grp, "\x1f".join(methods) if i == 0 and methods else None))
    with conn.cursor().copy("copy core.snapshot_anchor (name, kind, id, anchor) from stdin") as copy:
        for kind, anchors in snap.anchors.items():
            for ident, anchor in anchors.items():
                copy.write_row((name, kind, ident, anchor))
    conn.commit()


def load_snapshot(conn, name: str) -> Snapshot:
    snap = Snapshot()
    groups: dict[str, dict[str, set[int]]] = {}
    methods: dict[str, dict[str, set[str]]] = {}
    for r in conn.execute("select kind, member, grp, method from core.snapshot_member where name = %s", (name,)):
        groups.setdefault(r["kind"], {}).setdefault(r["member"], set())
        methods.setdefault(r["kind"], {}).setdefault(r["member"], set())
        if r["grp"] is not None:
            groups[r["kind"]][r["member"]].add(r["grp"])
        if r["method"]:
            methods[r["kind"]][r["member"]].update(r["method"].split("\x1f"))
    snap.groups = {k: {m: frozenset(g) for m, g in v.items()} for k, v in groups.items()}
    snap.methods = {k: {m: frozenset(g) for m, g in v.items()} for k, v in methods.items()}
    for r in conn.execute("select kind, id, anchor from core.snapshot_anchor where name = %s", (name,)):
        snap.anchors.setdefault(r["kind"], {})[r["id"]] = r["anchor"]
    conn.rollback()
    return snap

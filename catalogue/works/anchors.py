"""Load anchor works (v1: the GND snapshot) into work, work_title and work_relation.

Writes only what changed, so a repeat load of the same snapshot writes nothing:
work rows are upserted with "is distinct from", titles and part_of relations are diffed
against what is stored. A work whose row or titles changed gets a new updated_at, which
tells build-works that the work index changed.

part_of comes from GND's broaderTermPartitive, else from the leading part of the name
("Il trittico. Gianni Schicchi" -> the work whose full name is "Il trittico", same composer).
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from psycopg.types.json import Jsonb

from catalogue.progress import Progress
from catalogue.works import snapshot
from catalogue.works.model import AnchorWork
from catalogue.works.text import composer_key, normalize

log = logging.getLogger("catalogue.works.anchors")


@dataclass(frozen=True)
class LoadStats:
    works_written: int
    titles_written: int
    relations_written: int
    persons_linked: int


_WORK_COLUMNS = ("title", "work_type", "composer_person_id", "composer_text", "composer_key",
                 "language", "catalogue_no", "ids")


def _upsert_works(conn, works: list[AnchorWork]) -> dict[str, int]:
    """Upsert the batch; returns gnd -> id of the rows that were inserted or changed."""
    composer_gnds = sorted({w.composer_ids["gnd"] for w in works if "gnd" in w.composer_ids})
    persons = {r["gnd"]: r["id"] for r in conn.execute(
        "select id, gnd from person where gnd = any(%s)", (composer_gnds,))}
    rows = [(w.title, w.work_type, persons.get(w.composer_ids.get("gnd")), w.composer_name,
             composer_key(w.composer_name or ""), w.language, w.catalogue_no, Jsonb(w.other_ids),
             w.external_id) for w in works]
    cols = ", ".join(_WORK_COLUMNS)
    excluded = ", ".join(f"excluded.{c}" for c in _WORK_COLUMNS)
    written = {}
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(
                f"insert into work ({cols}, gnd, origin, status) values (%s, %s, %s, %s, %s, %s, %s, %s, %s,"
                f" 'gnd', 'authority') on conflict (gnd) do update set ({cols}, updated_at) = ({excluded}, now())"
                f" where ({', '.join('work.' + c for c in _WORK_COLUMNS)}) is distinct from ({excluded})"
                " returning id, gnd", row)
            hit = cur.fetchone()
            if hit:
                written[hit["gnd"]] = hit["id"]
    return written


def _sync_titles(conn, ids: dict[str, int], works: list[AnchorWork]) -> set[int]:
    """Make each work's GND titles match the record; returns the ids of works whose titles changed."""
    wanted: dict[tuple[int, str, str], str] = {}
    for w in works:
        wid = ids[w.external_id]
        for title, language, kind in w.titles:
            norm = normalize(title)
            if norm:
                wanted.setdefault((wid, norm, kind), title)
    stored = {(r["work_id"], r["normalized"], r["kind"]) for r in conn.execute(
        "select work_id, normalized, kind from work_title where source = 'gnd' and work_id = any(%s)",
        (sorted(ids.values()),))}
    add = [(k[0], wanted[k], k[1], k[2]) for k in wanted.keys() - stored]
    drop = sorted(stored - wanted.keys())
    with conn.cursor() as cur:
        if add:
            cur.executemany("insert into work_title (work_id, title, normalized, kind, source)"
                            " values (%s, %s, %s, %s, 'gnd') on conflict do nothing", add)
        for wid, norm, kind in drop:
            cur.execute("delete from work_title where work_id = %s and normalized = %s and kind = %s"
                        " and source = 'gnd'", (wid, norm, kind))
    return {a[0] for a in add} | {d[0] for d in drop}


def _sync_relations(conn, parents: dict[str, tuple[str | None, str | None, str | None]]) -> int:
    """part_of relations for all loaded GND works; returns the number of rows added or removed.

    parents: gnd -> (parent gnd, parent name, composer key).
    """
    ids = {r["gnd"]: r["id"] for r in conn.execute("select id, gnd from work where gnd = any(%s)",
                                                    (sorted(parents),))}
    names = sorted({p[1] for p in parents.values() if p[1]})
    by_name: dict[tuple[str, str | None], int] = {}
    for r in conn.execute("select w.id, wt.title, w.composer_key from work_title wt join work w on w.id = wt.work_id"
                          " where w.origin = 'gnd' and wt.kind = 'preferred' and wt.title = any(%s)", (names,)):
        by_name.setdefault((r["title"], r["composer_key"]), r["id"])
    wanted = set()
    for gnd_id, (parent_gnd, parent_name, key) in parents.items():
        child = ids.get(gnd_id)
        parent = ids.get(parent_gnd) if parent_gnd else by_name.get((parent_name, key))
        if child and parent and child != parent:
            wanted.add((child, parent, "authority" if parent_gnd else "authority_name"))
    stored = {(r["from_work_id"], r["to_work_id"], r["method"]) for r in conn.execute(
        "select from_work_id, to_work_id, method from work_relation where type = 'part_of' and source = 'gnd'")}
    add, drop = sorted(wanted - stored), sorted(stored - wanted)
    with conn.cursor() as cur:
        for child, parent, method in drop:
            cur.execute("delete from work_relation where from_work_id = %s and to_work_id = %s"
                        " and type = 'part_of' and source = 'gnd'", (child, parent))
        for child, parent, method in add:
            cur.execute("insert into work_relation (from_work_id, to_work_id, type, status, method, source)"
                        " values (%s, %s, 'part_of', 'confirmed', %s, 'gnd') on conflict (from_work_id, to_work_id, type)"
                        " do update set method = excluded.method", (child, parent, method))
        touched = sorted({c for c, _, _ in add + drop})
        if touched:
            cur.execute("update work set updated_at = now() where id = any(%s)", (touched,))
    return len(add) + len(drop)


def load(conn, works: Iterable[AnchorWork], batch: int = 5000, total: int | None = None) -> LoadStats:
    """Load GND anchor works; commits per batch. See the module docstring."""
    progress = Progress("load-works", total or 0)
    parents: dict[str, tuple[str | None, str | None, str | None]] = {}
    works_written = titles_written = persons_linked = 0
    chunk: list[AnchorWork] = []

    def flush() -> None:
        nonlocal works_written, titles_written, persons_linked
        if not chunk:
            return
        written = _upsert_works(conn, chunk)
        ids = {r["gnd"]: r["id"] for r in conn.execute(
            "select id, gnd from work where gnd = any(%s)", ([w.external_id for w in chunk],))}
        title_changed = _sync_titles(conn, ids, chunk)
        if title_changed - set(written.values()):
            conn.execute("update work set updated_at = now() where id = any(%s)",
                         (sorted(title_changed - set(written.values())),))
        works_written += len(set(written.values()) | title_changed)
        titles_written += len(title_changed)
        if written:
            persons_linked += conn.execute("select count(*) n from work where id = any(%s)"
                                           " and composer_person_id is not null",
                                           (sorted(written.values()),)).fetchone()["n"]
        conn.commit()
        progress.advance(len(chunk))
        chunk.clear()

    for work in works:
        parents[work.external_id] = (work.parent_external_id, work.parent_name,
                                     composer_key(work.composer_name or ""))
        chunk.append(work)
        if len(chunk) >= batch:
            flush()
    flush()
    relations_written = _sync_relations(conn, parents)
    conn.commit()
    log.info("%s", progress.line())
    return LoadStats(works_written, titles_written, relations_written, persons_linked)


def run(conn, path: Path) -> LoadStats:
    """Load a complete snapshot file (SnapshotMissing without its marker) and record the run."""
    snapshot.require_complete(path)
    stats = load(conn, snapshot.read_gnd(path), total=snapshot.count_records(path))
    conn.execute("insert into import_run (source_id, finished_at, status, n_changed, note)"
                 " values (null, now(), 'done', %s, %s)",
                 (stats.works_written, f"load-works (gnd): {stats}"))
    conn.commit()
    log.info("load-works: %s", stats)
    return stats

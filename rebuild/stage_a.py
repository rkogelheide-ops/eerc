"""Stage A: every record on its own, written with COPY.

Workers derive each record with today's code (mentions, credits, copies, issues); one
writer assigns the internal IDs in source order and sends the rows with COPY. Sources run
in the old incremental import's order (removed in #195/#236) and records keep their order in
the harvest, so the natural keys and the tie-breaks match the catalogue that chain built. Links between mentions are left to stage B.

During the load the secondary indexes, unique constraints and foreign keys of the written
tables are dropped (their definitions are read first and restored afterwards) and the disc
trigger is off: the loader writes one disc per record itself, as the trigger would.

The GIN indexes (trigram and full-text search of the website) are not restored here: no B step
reads them, and every B step's update of mention or mention_person would rewrite them (two
thirds of an update's time on the full data). Their definitions wait in _deferred_index until
create_deferred_indexes, after the B steps.
"""

import functools
import json
import logging
import multiprocessing
from itertools import islice
from types import SimpleNamespace
from collections.abc import Iterable, Iterator
from pathlib import Path

from catalogue.catalog import catalog_normalizer_version
from catalogue.importers import bnf, discogs, dnb, sbn, slub
from catalogue.importers.derive import (derive_pending, issue_rows, issues_of, matrix_field_issues, payload_hash,
                                       person_rows)
from catalogue.importers.model import SourceRecord
from catalogue.labels import default_registry, sync_labels
from catalogue.matrix_keys import matrix_normalizer_version
from catalogue.progress import Progress
from rebuild.cli import command
from rebuild.db import connect_build, rebuild_url
from rebuild.samples import read_sample, sampled_records
from rebuild.state import ensure_core, finish_step, start_step

log = logging.getLogger(__name__)

ORDER = ("slub", "dnb", "bnf", "discogs", "sbn")
IMPORTERS = {m.SOURCE_CODE: m for m in (slub, dnb, bnf, discogs, sbn)}
TABLES = ("disc", "source_record", "recording", "mention", "mention_person", "copy", "record_issue")
BATCH = 2000          # records per COPY round
CHUNK = 100           # records per worker task

COLUMNS = {
    "disc": ("id",),
    "source_record": ("id", "source_id", "external_id", "payload", "payload_hash", "title", "disc_id",
                      "issues_version"),
    "recording": ("id", "matrix_key", "family", "prefix", "number", "suffix"),
    "mention": ("id", "source_record_id", "matrix_raw", "matrix_variants", "side", "label", "catalog_no", "take",
                "matrix_uncertain", "normalizer_version", "title", "date_text", "year_from", "year_to",
                "catalog_url", "recording_id", "side_uncertain", "recording_place",
                "side_raw"),
    "mention_person": ("mention_id", "position", "name_as_credited", "role", "authority_hints", "role_category",
                       "role_term", "source_text"),
    "copy": ("mention_id", "institution", "rism_siglum", "shelfmark", "digitised", "listen_url", "access_note"),
    "record_issue": ("source_record_id", "position", "label_raw", "catalog_raw", "label_id", "parent_label_id",
                     "family", "catalog_key", "catalog_body", "kind", "qualifier", "uncertain",
                     "normalizer_version"),
}

_registry = None


def _derive(item: tuple[str, str, dict], importers: dict = IMPORTERS):
    """In a worker: one record -> (hash, title, mentions, issues). Record IDs are set by the writer."""
    global _registry
    if _registry is None:
        _registry = default_registry()
    code, external_id, payload = item
    importer = importers[code]
    title = getattr(importer, "record_title", lambda p: None)(payload)
    pending = derive_pending(importer, 0, external_id, payload, _registry)
    mentions = [(p.data, p.key, p.variants) for p in pending]
    issues = issues_of(importer, payload) + matrix_field_issues(_registry, [p.data for p in pending])
    return payload_hash(payload), title, mentions, issues


def _drop_load_structures(conn) -> list[str]:
    """Drop the written tables' foreign keys, unique constraints and secondary indexes; returns the
    statements that restore them, in order."""
    tables = list(TABLES)
    cons = conn.execute(
        "select c.conname, c.conrelid::regclass::text tbl, c.contype, pg_get_constraintdef(c.oid) def"
        " from pg_constraint c join pg_class t on t.oid = c.conrelid"
        " where t.relnamespace = current_schema()::regnamespace and t.relname = any(%s)"
        " and c.contype in ('f', 'u') order by c.contype = 'f' desc, c.conname", (tables,)).fetchall()
    idx = conn.execute(
        "select i.indexname, i.indexdef from pg_indexes i"
        " where i.schemaname = current_schema() and i.tablename = any(%s)"
        " and not exists (select 1 from pg_constraint c where c.conindid = (quote_ident(i.schemaname) || '.' ||"
        "  quote_ident(i.indexname))::regclass)", (tables,)).fetchall()
    for c in cons:                                            # foreign keys first
        conn.execute(f'alter table {c["tbl"]} drop constraint "{c["conname"]}"')
    for i in idx:
        conn.execute(f'drop index "{i["indexname"]}"')
    restore = [i["indexdef"] for i in idx]
    restore += [f'alter table {c["tbl"]} add constraint "{c["conname"]}" {c["def"]}'
                for c in sorted(cons, key=lambda c: c["contype"] == "f")]   # unique before foreign keys
    return restore


def _start(conn, table: str) -> int:
    """The next value of the table's ID sequence, without taking it."""
    row = conn.execute(f"select last_value, is_called from {table}_id_seq").fetchone()
    return row["last_value"] + 1 if row["is_called"] else row["last_value"]


class _Writer:
    """Assigns IDs and buffers the rows of one COPY round."""

    def __init__(self, conn, registry):
        self.conn = conn
        self.registry = registry
        self.matrix_version = matrix_normalizer_version(registry)
        self.issues_version = catalog_normalizer_version(registry)
        self.sources = {r["code"]: r["id"] for r in conn.execute("select id, code from source")}
        # Every table continues its sequence: discs and recordings start above every registered
        # public ID (#199); records and mentions start at 1 in a fresh build schema and continue
        # after the rows a schema already holds (a second load, e.g. in the tests).
        self.next = {t: _start(conn, t) for t in ("source_record", "mention", "disc", "recording")}
        # A fresh build schema has none; a second load reuses the recordings of the first.
        self.recordings: dict[str, int] = {r["matrix_key"]: r["id"]
                                           for r in conn.execute("select id, matrix_key from recording")}
        self.counts = dict.fromkeys(TABLES, 0)
        self.rows = {t: [] for t in TABLES}

    def _id(self, table: str) -> int:
        n = self.next[table]
        self.next[table] = n + 1
        return n

    def add(self, code: str, external_id: str, payload: dict, derived) -> None:
        h, title, mentions, issues = derived
        rid = self._id("source_record")
        disc = self._id("disc")
        self.rows["disc"].append((disc,))
        self.rows["source_record"].append((rid, self.sources[code], external_id,
                                           json.dumps(payload, ensure_ascii=False), h, title, disc,
                                           self.issues_version))
        for data, key, variants in mentions:
            recording = None
            if key.linkable:
                recording = self.recordings.get(key.key)
                if recording is None:
                    recording = self.recordings[key.key] = self._id("recording")
                    self.rows["recording"].append((recording, key.key, key.family, key.prefix, key.number,
                                                   key.suffix))
            mid = self._id("mention")
            self.rows["mention"].append((
                mid, rid, data.matrix_raw, list(data.matrix_variants) + variants, data.side, data.label,
                data.catalog_no, key.take, key.uncertain, self.matrix_version, data.title, data.date_text,
                data.year_from, data.year_to, data.catalog_url, recording, data.side_uncertain,
                data.recording_place, data.side_raw))
            self.rows["mention_person"] += person_rows(SimpleNamespace(data=data), mid)
            self.rows["copy"] += [(mid, c.institution, c.rism_siglum, c.shelfmark, c.digitised, c.listen_url,
                                   c.access_note) for c in data.copies]
        self.rows["record_issue"] += issue_rows(self.registry, rid, issues)

    def flush(self) -> None:
        with self.conn.cursor() as cur:
            for table in TABLES:
                rows = self.rows[table]
                if not rows:
                    continue
                with cur.copy(f"copy {table} ({', '.join(COLUMNS[table])}) from stdin") as copy:
                    for row in rows:
                        copy.write_row(row)
                self.counts[table] += len(rows)
                self.rows[table] = []

    def set_sequences(self) -> None:
        for table in ("disc", "source_record", "mention", "recording", "copy", "record_issue"):
            self.conn.execute(f"select setval(pg_get_serial_sequence('{table}', 'id'),"
                              f" greatest((select max(id) from {table}), 1))")


def _items(sources: dict[str, Iterable[SourceRecord]]) -> Iterator[tuple[str, str, dict]]:
    for code in ORDER:
        if code not in sources:
            continue
        seen = set()
        for rec in sources[code]:
            if rec.external_id in seen:      # as the old incremental import: a repeated record counts once
                continue
            seen.add(rec.external_id)
            yield code, rec.external_id, rec.payload


def run_stage_a(url: str, schema: str, sources: dict[str, Iterable[SourceRecord]],
                workers: int = 2, total: int = 0, importers: dict | None = None) -> dict[str, int]:
    """Load the records of sources into the build schema; returns the row counts per table.

    importers: an importer per source code that replaces IMPORTERS[code] (tests); only with
    workers=1, as the pool's workers derive with IMPORTERS."""
    unknown = set(sources) - set(ORDER)
    if unknown:
        raise ValueError(f"unknown sources: {sorted(unknown)}")
    if importers and workers > 1:
        raise ValueError("an importer override needs workers=1")
    derive = functools.partial(_derive, importers=IMPORTERS | importers) if importers else _derive
    registry = default_registry()
    with connect_build(schema, url) as conn:
        sync_labels(conn, registry)
        writer = _Writer(conn, registry)
        restore = _drop_load_structures(conn)
        conn.execute("alter table source_record disable trigger source_record_disc_insert")
        pool = multiprocessing.get_context("fork").Pool(workers) if workers > 1 else None
        try:
            progress = Progress("A records", total, logger=log)
            for batch in _batches(_items(sources), BATCH):
                results = pool.map(_derive, batch, CHUNK) if pool else map(derive, batch)
                for item, result in zip(batch, results):
                    writer.add(*item, result)
                writer.flush()
                progress.advance(len(batch))
            log.info("%s", progress.line())
        finally:
            if pool:
                pool.close()
                pool.join()
        conn.execute("alter table source_record enable trigger source_record_disc_insert")
        deferred = [st for st in restore if " USING gin " in st]
        for statement in restore:
            if statement not in deferred:
                conn.execute(statement)
        conn.execute("create table _deferred_index (position int not null, statement text not null)")
        with conn.cursor().copy("copy _deferred_index (position, statement) from stdin") as copy:
            for position, statement in enumerate(deferred):
                copy.write_row((position, statement))
        writer.set_sequences()
        conn.execute("analyze")
        conn.commit()
    return writer.counts


def create_deferred_indexes(conn) -> int:
    """Create the GIN indexes stage A left out, then drop their list; returns how many were created."""
    if conn.execute("select to_regclass('_deferred_index') t").fetchone()["t"] is None:
        return 0
    conn.execute("set maintenance_work_mem = '512MB'")   # 64 MB by default: an index build in many passes
    statements = [r["statement"] for r in conn.execute("select statement from _deferred_index order by position")]
    for statement in statements:
        conn.execute(statement)
    conn.execute("drop table _deferred_index")
    conn.execute("reset maintenance_work_mem")
    return len(statements)


def _batches(items: Iterator, size: int) -> Iterator[list]:
    it = iter(items)
    while batch := list(islice(it, size)):
        yield batch


def data_dir(root: Path, code: str) -> Path:
    """The harvest folder of a source under the data root (README: sbn has its own folder)."""
    return root / "sbn" if code == "sbn" else root


def run(args) -> None:
    """stage-a --sample <file> --build <n>: load the sample's records from the harvests."""
    url = rebuild_url()
    keys = read_sample(args.sample)
    sources = {code: sampled_records(IMPORTERS[code], data_dir(args.data, code), keys) for code in ORDER}
    schema = f"build_{args.build}"
    with connect_build("core", url) as conn:
        ensure_core(conn)
        step = start_step(conn, "A", args.sample.stem)
        conn.commit()
    try:
        counts = run_stage_a(url, schema, sources, args.workers)
    except BaseException:
        with connect_build("core", url) as conn:
            finish_step(conn, step, 0, "failed")
            conn.commit()
        raise
    with connect_build("core", url) as conn:
        finish_step(conn, step, counts["source_record"], "done")
        conn.commit()
    print(counts)


def _arguments(parser) -> None:
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--build", type=int, required=True)
    parser.add_argument("--data", type=Path, default=Path("/data"))
    parser.add_argument("--workers", type=int, default=2)


run.arguments = _arguments
command("stage-a")(run)

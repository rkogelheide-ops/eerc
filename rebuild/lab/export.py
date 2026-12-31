"""lab-export: the live build's person, disc and work data as Parquet files (#366).

    python -m rebuild lab-export OUT [--ignore-build-state]      (uses CATALOGUE_DATABASE_URL)

Writes OUT/build-<N>. Everything is read in one read-only, repeatable-read transaction, one query
at a time. The tables are read by disk blocks (ctid), not by ID: the build updates rows, so
neighbouring IDs lie scattered on disk and an ID range takes about seven times as long.

The server's row count is compared with the file's. The files grow in build-<N>.part, which gets its
final name only when all is written; an export that stops leaves the .part folder behind.
"""

import json
import logging
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

import psycopg
from psycopg.rows import dict_row

from catalogue.disc_merge import (DNB_LINKS_FROM, DNB_LINKS_WHERE, DNB_TARGET_SQL, ORDER_NO_SQL, SLUB_SHELFMARKS_FROM,
                                  SLUB_SHELFMARKS_WHERE)
from catalogue.progress import Progress
from catalogue.works.index import RESOLVED
from rebuild.cli import command
from rebuild.db import rebuild_url
from rebuild.lab.files import FORMAT, MANIFEST, PART, duckdb_session, quoted

log = logging.getLogger(__name__)

RANGES = 20
TIMEOUT_S = 60
LONG_QUERY_S = 60
RUNNING_STEP_HOURS = 6          # a step older than a job's time limit is a leftover of a crash
MIN_FREE_BYTES = 2**30
TEXT = "TEXT"                   # free text: may hold tabs, line breaks and backslashes


class LabExportError(RuntimeError):
    """The export did not start or its files are not complete."""


class Table(NamedTuple):
    name: str
    source: str                             # the from clause; the ranged table has the alias t
    ranged: str                             # the table whose blocks are read range by range
    columns: dict[str, tuple[str, str]]     # file column -> (SQL expression, DuckDB type or TEXT)
    where: str = "true"                     # the rows to export


TABLES = (
    Table("credit", "mention_person t", "mention_person", {
        "mention_id": ("t.mention_id", "BIGINT"), "position": ("t.position", "INTEGER"),
        "name": ("t.name_as_credited", TEXT), "source_text": ("t.source_text", TEXT),
        "category": ("t.role_category", "VARCHAR"), "no_role": ("t.role is null and t.role_term is null", "BOOLEAN"),
        "no_hint": ("cardinality(t.authority_hints) = 0", "BOOLEAN"),
        "person_id": ("t.person_id", "BIGINT"), "method": ("t.link_method", "VARCHAR")}),
    Table("mention", "mention t", "mention", {
        "mention_id": ("t.id", "BIGINT"), "record_id": ("t.source_record_id", "BIGINT"),
        "title": ("t.title", TEXT), "side": ("t.side", TEXT),
        "recording_id": ("coalesce(t.own_recording_id, t.recording_id)", "BIGINT"),
        "merged_recording_id": ("t.recording_id", "BIGINT"), "matrix_raw": ("t.matrix_raw", TEXT),
        "own_ok": ("coalesce(t.link_status in ('confirmed', 'candidate'), false)", "BOOLEAN"),
        "confirmed": ("coalesce(t.link_status = 'confirmed', false)", "BOOLEAN")}),
    Table("record", "source_record t join source s on s.id = t.source_id", "source_record", {
        "record_id": ("t.id", "BIGINT"), "source": ("s.code", "VARCHAR"),
        "holding": ("s.kind = 'holding'", "BOOLEAN"), "external_id": ("t.external_id", TEXT),
        "disc_id": ("t.disc_id", "BIGINT"), "own_disc_id": ("t.own_disc_id", "BIGINT"),
        "order_no": (f"case when s.code = 'slub' then {ORDER_NO_SQL} end", TEXT)}),
    Table("person", "person t", "person", {
        "person_id": ("t.id", "BIGINT"), "name": ("t.name", TEXT), "birth": ("t.birth_text", TEXT),
        "death": ("t.death_text", TEXT), "gnd": ("t.gnd", TEXT), "wikidata": ("t.wikidata", TEXT),
        "discogs": ("t.discogs", TEXT), "bnf": ("t.bnf", TEXT), "sbn": ("t.sbn", TEXT),
        "kind": ("t.kind", "VARCHAR")}),
    Table("work", "work t left join person_redirect pr on pr.old_id = t.composer_person_id", "work", {
        "work_id": ("t.id", "BIGINT"), "composer_id": ("coalesce(pr.new_id, t.composer_person_id)", "BIGINT"),
        "origin": ("t.origin", "VARCHAR"), "title": ("t.title", TEXT), "composer_key": ("t.composer_key", TEXT),
        "catalogue_no": ("t.catalogue_no", TEXT), "work_type": ("t.work_type", TEXT)}),
    Table("work_relation", "work_relation t", "work_relation", {
        "child": (RESOLVED.format("t.from_work_id"), "BIGINT"), "parent": (RESOLVED.format("t.to_work_id"), "BIGINT"),
        "from_work": ("t.from_work_id", "BIGINT"), "to_work": ("t.to_work_id", "BIGINT")}, "t.type = 'part_of'"),
    Table("mention_work", "mention_work t", "mention_work", {
        "mention_id": ("t.mention_id", "BIGINT"), "work_id": ("t.work_id", "BIGINT"),
        "method": ("t.method", "VARCHAR"), "status": ("t.status", "VARCHAR"), "segment": ("t.segment", TEXT),
        "confidence": ("t.confidence", "DOUBLE"), "side_uncertain": ("t.side_uncertain", "BOOLEAN"),
        "title_kind": ("t.title_kind", "VARCHAR")}),
    Table("work_redirect", "work_redirect t", "work_redirect", {
        "old_id": ("t.old_id", "BIGINT"), "new_id": ("t.new_id", "BIGINT")}),
    Table("issue", "record_issue t", "record_issue", {
        "record_id": ("t.source_record_id", "BIGINT"), "kind": ("t.kind", "VARCHAR"), "family": ("t.family", TEXT),
        "label_id": ("t.label_id", "BIGINT"), "catalog_body": ("t.catalog_body", TEXT),
        "uncertain": ("t.uncertain", "BOOLEAN"), "label_raw": ("t.label_raw", TEXT),
        "catalog_raw": ("t.catalog_raw", TEXT)}),
    Table("recording", "recording t", "recording", {
        "recording_id": ("t.id", "BIGINT"), "matrix_key": ("t.matrix_key", TEXT)}),
    Table("dnb_link", DNB_LINKS_FROM, "source_record", {
        "record_id": ("t.id", "BIGINT"), "target_external_id": (DNB_TARGET_SQL, TEXT)}, DNB_LINKS_WHERE),
    Table("slub_shelfmark", SLUB_SHELFMARKS_FROM, "source_record", {
        "record_id": ("t.id", "BIGINT"), "shelfmark": ("shelfmark", TEXT)}, SLUB_SHELFMARKS_WHERE),
    Table("disc_decision", "disc_match_decision t join source a on a.id = t.source_a"
                           " join source b on b.id = t.source_b", "disc_match_decision", {
        "source_a": ("a.code", "VARCHAR"), "external_a": ("t.external_a", TEXT),
        "source_b": ("b.code", "VARCHAR"), "external_b": ("t.external_b", TEXT), "status": ("t.status", "VARCHAR")}),
)


def _connect(url: str, schema: str) -> psycopg.Connection:
    conn = psycopg.connect(url, row_factory=dict_row, connect_timeout=5, options=(
        f"-c search_path={schema},public -c statement_timeout={TIMEOUT_S * 1000}"
        " -c default_transaction_read_only=on -c max_parallel_workers_per_gather=0"))
    conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
    return conn


def _check_idle(conn, ignore_build_state: bool) -> None:
    """LabExportError while another query or a build is running: one heavy database user at a time."""
    other = conn.execute(
        "select left(query, 80) query, extract(epoch from clock_timestamp() - query_start)::int s"
        " from pg_stat_activity where datname = current_database() and pid <> pg_backend_pid()"
        " and state = 'active' and backend_type = 'client backend'"
        " and clock_timestamp() - query_start > make_interval(secs => %s) order by query_start limit 1",
        (LONG_QUERY_S,)).fetchone()
    if other:
        raise LabExportError(f"another query has been running for {other['s']} s: {other['query']}")
    if ignore_build_state or conn.execute("select to_regclass('core.build_state') t").fetchone()["t"] is None:
        return
    step = conn.execute(
        "select sample, step, started_at from core.build_state where status = 'running'"
        " and started_at > clock_timestamp() - make_interval(hours => %s) order by id desc limit 1",
        (RUNNING_STEP_HOURS,)).fetchone()
    if step:
        raise LabExportError(f"build {step['sample']} is in step {step['step']} since {step['started_at']:%Y-%m-%d %H:%M};"
                             " if it has crashed, use --ignore-build-state")


def _ranges(conn, table: Table, n: int) -> list[str]:
    """The where clauses that split a table into n runs of disk blocks; the last one is open."""
    blocks = conn.execute("select pg_relation_size(%s::regclass) / 8192 b", (table.ranged,)).fetchone()["b"]
    n = max(1, min(n, blocks))
    limits = [blocks * i // n for i in range(n)]
    return [f"t.ctid >= '({a},0)'" + (f" and t.ctid < '({b},0)'" if b is not None else "")
            for a, b in zip(limits, [*limits[1:], None])]


def _query(table: Table) -> str:
    """Free text goes out as a JSON string: JSON escapes tabs and line breaks, so COPY's text format
    adds nothing but doubled backslashes, which _to_parquet takes back."""
    return "select " + ", ".join(f"to_json({sql})::text" if kind == TEXT else sql
                                 for sql, kind in table.columns.values()) + f" from {table.source} where {table.where}"


def copy_range(conn, query: str, out) -> int:
    """Copy one query to the open file; returns the server's row count."""
    with conn.cursor() as cur:
        with cur.copy(f"copy ({query}) to stdout") as copy:
            for data in copy:
                out.write(data)
        return cur.rowcount


def _to_parquet(db, table: Table, tsv: Path, parquet: Path) -> int:
    """Turn the TSV into Parquet; returns the rows of the Parquet file."""
    kinds = ", ".join(f"'{c}': '{'VARCHAR' if kind == TEXT else kind}'" for c, (_, kind) in table.columns.items())
    values = ", ".join(f"json_extract_string(replace({c}, '\\\\', '\\'), '$') as {c}" if kind == TEXT else c
                       for c, (_, kind) in table.columns.items())
    db.execute(f"copy (select {values} from read_csv({quoted(tsv)}, delim = '\t', header = false, quote = '',"
               f" escape = '', nullstr = '\\N', columns = {{{kinds}}}, auto_detect = false,"
               f" max_line_size = 4000000)) to {quoted(parquet)} (format parquet, compression zstd)")
    return db.execute(f"select count(*) from read_parquet({quoted(parquet)})").fetchone()[0]


def code_commit() -> str:
    """The commit of the running code, with "+changes" when tracked files differ from it."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=Path(__file__).parent, capture_output=True, text=True, check=True).stdout
    try:
        return git("rev-parse", "HEAD").strip() + ("+changes" if git("status", "--porcelain", "-uno").strip() else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def export_lab(url: str, out: Path, schema: str = "live", ranges: int = RANGES,
               ignore_build_state: bool = False) -> Path:
    """Write the export of the schema's build to out/build-<N> and return that folder."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(out).free
    if free < MIN_FREE_BYTES:
        raise LabExportError(f"only {free / 2**30:.1f} GB free at {out}")
    started = time.monotonic()
    with _connect(url, schema) as conn:
        _check_idle(conn, ignore_build_state)
        build = conn.execute("select scope, build from build_info").fetchone()
        folder = out / f"build-{build['build']}"
        part = folder.with_name(folder.name + PART)
        for path in (folder, part):
            if path.exists():
                raise LabExportError(f"{path} exists already; remove it by hand for a new export")
        part.mkdir()
        plan = [(table, _ranges(conn, table, ranges)) for table in TABLES]
        progress = Progress("lab-export: block ranges read", sum(len(where) for _, where in plan), logger=log)
        tables = {}
        db = duckdb_session(part / "duckdb")
        try:
            for table, clauses in plan:
                tsv, rows = part / f"{table.name}.tsv", 0
                with open(tsv, "wb") as f:
                    for where in clauses:
                        rows += copy_range(conn, f"{_query(table)} and {where}", f)
                        progress.advance(1)
                written = _to_parquet(db, table, tsv, part / f"{table.name}.parquet")
                if written != rows:
                    raise LabExportError(f"{table.name}: the server sent {rows} rows, the file has {written}")
                tsv.unlink()
                tables[table.name] = {"rows": rows, "columns": list(table.columns)}
                log.info("%s: %d rows", table.name, rows)
        finally:
            db.close()
    shutil.rmtree(part / "duckdb", ignore_errors=True)
    manifest = {"format": FORMAT, "scope": build["scope"], "build": build["build"], "commit": code_commit(),
                "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "seconds": round(time.monotonic() - started, 1), "tables": tables}
    (part / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    part.rename(folder)
    log.info("%s written in %.0f s", folder, time.monotonic() - started)
    return folder


def run_export(args) -> None:
    try:
        print(export_lab(rebuild_url(), args.out, ignore_build_state=args.ignore_build_state))
    except LabExportError as exc:
        raise SystemExit(f"lab-export: {exc}") from exc


def _arguments(parser) -> None:
    parser.add_argument("out", type=Path, help="folder outside Git; the export becomes OUT/build-<N>")
    parser.add_argument("--ignore-build-state", action="store_true",
                        help="export although a build step is recorded as running (left by a crash)")


run_export.arguments = _arguments
command("lab-export")(run_export)

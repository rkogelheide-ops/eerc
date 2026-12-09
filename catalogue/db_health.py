"""Read-only report on the state of the catalogue database (job command `db-health`).

Used by the Diagnose workflow (`.github/workflows/diagnose.yml`) to find out why an
environment's database is slow or blocked, and locally:

    python -m catalogue.jobs db-health

Design: docs/superpowers/specs/2026-12-09-observability-design.md, section 1.

Rules, because it runs against a database that may already be in trouble:
- The connection is read-only, has a statement and a lock timeout, and is in autocommit
  mode, so a cancelled statement does not abort the following sections.
- It never takes the pipeline lock and never waits for it; it only reports who holds it.
- Every section is written and flushed as soon as it is done; a total time budget skips
  the rest, so a hanging database still yields a partial report.
- Query texts of other sessions are shown with their literals replaced by "?", so no
  search text or other value reaches the report.
- Each output line starts with a sequence number ("0001| ") so the lines can be put back
  in order after Log Analytics ingestion; the last line is "NNNN| db-health end".
"""

import re
import sys
import time
from collections.abc import Callable
from typing import TextIO

import psycopg
from psycopg.rows import dict_row

from catalogue.db import PIPELINE_LOCK, database_url

CONNECT_TIMEOUT_S = 10
CONNECT_OPTIONS = ("-c default_transaction_read_only=on -c statement_timeout=30000"
                   " -c lock_timeout=2000 -c application_name=eerc-db-health")
DEFAULT_BUDGET_S = 300
END_MARKER = "db-health end"
QUERY_CHARS = 200
LARGEST_TABLES = 15

_DOLLAR = re.compile(r"\$((?:[A-Za-z_][A-Za-z0-9_]*)?)\$.*?\$\1\$", re.S)
_ESTRING = re.compile(r"[Ee]'(?:\\.|''|[^'\\])*'")
_STRING = re.compile(r"'(?:''|[^'])*'")
_NUMBER = re.compile(r"(?<![\w$.])(?:0[xX][0-9a-fA-F_]+|\d[\d_]*(?:\.\d*)?(?:[eE][+-]?\d+)?"
                     r"|\.\d+(?:[eE][+-]?\d+)?)(?![\w.])")
_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)
_OPEN_LITERAL = re.compile(r"'|\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")
_SPACE = re.compile(r"\s+")


def mask_literals(query: str, limit: int = QUERY_CHARS) -> str:
    """The query with string and number literals replaced by "?", on one line, cut to limit.

    pg_stat_activity cuts long queries (track_activity_query_size), so a literal may have
    no closing quote: the text is cut at any quote left over, never shown past it.
    """
    text = _DOLLAR.sub("?", query or "")
    text = _ESTRING.sub("?", text)
    text = _STRING.sub("?", text)
    text = _COMMENT.sub(" ", text)
    leftover = _OPEN_LITERAL.search(text)
    if leftover:
        text = text[:leftover.start()] + "?…"
    text = _NUMBER.sub("?", text)
    text = _SPACE.sub(" ", text).strip()
    return text if len(text) <= limit else text[:limit] + "…"


_URL_CREDENTIALS = re.compile(r"(\w+://)[^/@\s]+@")
_PASSWORD = re.compile(r"(password\s*=\s*)\S+", re.I)


def strip_credentials(message: str) -> str:
    """The message without user names and passwords embedded in URLs or connection strings."""
    return _PASSWORD.sub(r"\1***", _URL_CREDENTIALS.sub(r"\1***@", message))


def open_connection(url: str | None = None) -> psycopg.Connection:
    """A read-only, autocommit connection with statement and lock timeouts."""
    return psycopg.connect(database_url(url), row_factory=dict_row, connect_timeout=CONNECT_TIMEOUT_S,
                           autocommit=True, options=CONNECT_OPTIONS)


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def _cell(value) -> str:
    if value is None:
        return ""
    text = str(value).replace("|", "\\|").replace("\n", " ")
    return text


def _table(rows: list[dict], empty: str = "none") -> str:
    if not rows:
        return f"_{empty}_"
    columns = list(rows[0].keys())
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(_cell(r[c]) for c in columns) + " |" for r in rows]
    return "\n".join(lines)


def _fields(row: dict) -> str:
    return "\n".join(f"- {k}: {_cell(v)}" for k, v in row.items())


# ---------------------------------------------------------------------------
# Sections: each takes the connection and returns Markdown
# ---------------------------------------------------------------------------

def _server(conn) -> str:
    row = conn.execute(
        "select version() as version,"
        " pg_postmaster_start_time() as started,"
        " date_trunc('second', now() - pg_postmaster_start_time()) as uptime,"
        " pg_size_pretty(pg_database_size(current_database())) as database_size").fetchone()
    return _fields(row)


def _connections(conn) -> str:
    states = conn.execute(
        "select coalesce(state, backend_type) as state, count(*) as sessions"
        " from pg_stat_activity group by 1 order by 2 desc").fetchall()
    limits = conn.execute(
        "select current_setting('max_connections') as max_connections,"
        " current_setting('superuser_reserved_connections') as superuser_reserved,"
        " current_setting('reserved_connections', true) as reserved").fetchone()
    return _table(states) + "\n\n" + _fields(limits)


_SESSION_COLUMNS = (
    "pid, usename as user, application_name as app, backend_type,"
    " state, wait_event_type, wait_event,"
    " date_trunc('second', now() - xact_start) as in_transaction,"
    " date_trunc('second', now() - query_start) as in_query,"
    " pg_blocking_pids(pid) as blocked_by, query")


def _sessions_rows(conn, condition: str, order: str) -> list[dict]:
    rows = conn.execute(
        f"select {_SESSION_COLUMNS} from pg_stat_activity"
        f" where pid <> pg_backend_pid() and {condition} order by {order}").fetchall()
    for r in rows:
        r["query"] = mask_literals(r["query"])
    return rows


def _sessions(conn) -> str:
    rows = _sessions_rows(conn, "state is not null and state <> 'idle'"
                                " and state not like 'idle in transaction%'", "query_start")
    text = _table(rows, "no active session besides this report")
    if any(r["query"] == "<insufficient privilege>" for r in rows):
        text += "\n\n_Some query texts need the role pg_read_all_stats._"
    return text


def _idle_in_transaction(conn) -> str:
    return _table(_sessions_rows(conn, "state like 'idle in transaction%'", "xact_start"))


def _locks(conn) -> str:
    waiting = conn.execute(
        "select l.pid, l.locktype, l.relation::regclass::text as relation, l.mode,"
        " pg_blocking_pids(l.pid) as blocked_by,"
        " date_trunc('second', now() - a.query_start) as waiting_for"
        " from pg_locks l join pg_stat_activity a using (pid)"
        " where not l.granted order by a.query_start").fetchall()
    holder = conn.execute(
        "select l.pid, a.application_name as app,"
        " date_trunc('second', now() - a.backend_start) as connected_for"
        " from pg_locks l join pg_stat_activity a using (pid)"
        " where l.locktype = 'advisory' and l.granted and l.classid = 0 and l.objid = %s"
        "   and l.database = (select oid from pg_database where datname = current_database())",
        (PIPELINE_LOCK,)).fetchone()
    lines = ["Locks not granted:", "", _table(waiting), ""]
    if holder:
        lines.append(f"pipeline lock: held by pid {holder['pid']} ({holder['app'] or 'no name'},"
                     f" connected for {holder['connected_for']})")
    else:
        lines.append("pipeline lock: free")
    return "\n".join(lines)


def _vacuum(conn) -> str:
    running = conn.execute(
        "select p.pid, p.relid::regclass::text as relation, p.phase,"
        " p.heap_blks_scanned, p.heap_blks_total"
        " from pg_stat_progress_vacuum p order by p.pid").fetchall()
    tables = conn.execute(
        "select relname as table, pg_size_pretty(pg_total_relation_size(relid)) as size,"
        " n_live_tup as live, n_dead_tup as dead, n_mod_since_analyze as changed_since_analyze,"
        " last_vacuum, last_autovacuum, last_analyze, last_autoanalyze"
        " from pg_stat_user_tables where schemaname = 'public'"
        " order by pg_total_relation_size(relid) desc limit %s", (LARGEST_TABLES,)).fetchall()
    return "Running vacuums:\n\n" + _table(running) + "\n\nLargest tables:\n\n" + _table(tables)


def _start_page(conn) -> str:
    from catalogue.figures import stored_figures
    from catalogue.web.queries.sources import SOURCES_SQL

    lines = []
    t0 = time.perf_counter()
    figures = stored_figures(conn)
    ms = (time.perf_counter() - t0) * 1000
    lines.append(f"- stored figures: {ms:.0f} ms"
                 + ("" if figures else " (no stored figures: the website would compute them live)"))
    t0 = time.perf_counter()
    conn.execute(SOURCES_SQL).fetchall()
    lines.append(f"- source list: {(time.perf_counter() - t0) * 1000:.0f} ms")
    return "\n".join(lines)


_SETTINGS = ("shared_buffers", "work_mem", "effective_cache_size", "max_connections", "autovacuum",
             "log_min_duration_statement", "log_lock_waits", "log_autovacuum_min_duration")


def _settings(conn) -> str:
    rows = conn.execute(
        "select name, setting, unit from pg_settings where name = any(%s) order by name",
        (list(_SETTINGS),)).fetchall()
    return _table(rows)


SECTIONS: list[tuple[str, Callable]] = [
    ("Server", _server),
    ("Connections", _connections),
    ("Sessions", _sessions),
    ("Idle in transaction", _idle_in_transaction),
    ("Locks", _locks),
    ("Vacuum", _vacuum),
    ("Start page", _start_page),
    ("Settings", _settings),
]


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

class _NumberedWriter:
    """Writes text as numbered lines and flushes after each block."""

    def __init__(self, out: TextIO):
        self.out = out
        self.n = 0

    def write(self, text: str = "") -> None:
        for line in text.split("\n"):
            self.n += 1
            self.out.write(f"{self.n:04d}| {line}\n")
        self.out.flush()


def _error_text(exc: Exception) -> str:
    if isinstance(exc, psycopg.errors.LockNotAvailable):
        return "lock wait: a table this section reads is locked (lock_timeout 2 s); see Locks"
    message = strip_credentials(str(exc).strip()).splitlines()
    return f"Error: {type(exc).__name__}: {message[0] if message else ''}"


def run(url: str | None = None, out: TextIO | None = None, budget_s: float = DEFAULT_BUDGET_S) -> None:
    """Write the report to out (default stdout). Never raises; always ends with the end marker."""
    w = _NumberedWriter(out or sys.stdout)
    started = time.monotonic()
    w.write(f"# Database health ({time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} UTC)")
    try:
        conn = open_connection(url)
    except Exception as exc:  # also a missing CATALOGUE_DATABASE_URL: the report must end
        took = time.monotonic() - started
        w.write(f"\ncould not connect after {took:.1f} s: {type(exc).__name__}:"
                f" {strip_credentials(str(exc).strip())}")
        w.write(END_MARKER)
        return
    with conn:
        for title, section in SECTIONS:
            w.write(f"\n## {title}\n")
            if time.monotonic() - started >= budget_s:
                w.write("skipped: time budget used")
                continue
            t0 = time.monotonic()
            try:
                body = section(conn)
            except Exception as exc:  # any failure: report it and go on to the next section
                body = _error_text(exc)
            w.write(body)
            w.write(f"\n_{time.monotonic() - t0:.1f} s_")
    w.write(END_MARKER)

"""The read-only database report (python -m catalogue.jobs db-health) against the test database."""

import io
import threading
import time

import psycopg
import pytest

from catalogue import db_health, jobs
from catalogue.db import connect, pipeline_lock


def report(url, **kw):
    out = io.StringIO()
    db_health.run(url, out=out, **kw)
    return out.getvalue()


def test_db_health_reports_all_sections(catalogue_db, catalogue_db_url):
    text = report(catalogue_db_url)
    for heading in ("Server", "Connections", "Sessions", "Idle in transaction", "Locks", "Vacuum",
                    "Start page", "Settings"):
        assert f"## {heading}" in text, heading
    assert text.rstrip().endswith("db-health end")


def test_output_lines_are_numbered_in_order(catalogue_db, catalogue_db_url):
    numbers = [int(line.split("|", 1)[0]) for line in report(catalogue_db_url).splitlines()]
    assert numbers == list(range(1, len(numbers) + 1))


def test_db_health_connection_cannot_write(catalogue_db_url):
    with db_health.open_connection(catalogue_db_url) as conn:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute("create temp table t (x int)")


def test_a_failing_section_does_not_stop_the_others(catalogue_db, catalogue_db_url, monkeypatch):
    def slow(conn):
        conn.execute("set statement_timeout = 100")
        try:
            conn.execute("select pg_sleep(1)")
        finally:
            conn.execute("reset statement_timeout")
        return ""

    def broken(conn):
        raise KeyError("not a database error")
    monkeypatch.setattr(db_health, "SECTIONS", [("Slow", slow), ("Broken", broken)] + db_health.SECTIONS)
    text = report(catalogue_db_url)
    assert "QueryCanceled" in text and "KeyError" in text
    assert "## Settings" in text and text.rstrip().endswith("db-health end")


def test_db_health_reports_but_does_not_take_the_pipeline_lock(catalogue_db, catalogue_db_url, monkeypatch):
    seen = []

    def own_locks(conn):
        # runs inside the report, on its own connection, after every other section
        seen.append(conn.execute(
            "select count(*) n from pg_locks where locktype = 'advisory' and pid = pg_backend_pid()"
        ).fetchone()["n"])
        return ""
    monkeypatch.setattr(db_health, "SECTIONS", db_health.SECTIONS + [("Own locks", own_locks)])
    with connect(catalogue_db_url) as other, pipeline_lock(other):
        assert "pipeline lock: held" in report(catalogue_db_url)
    assert seen == [0]


def test_free_pipeline_lock_is_reported(catalogue_db, catalogue_db_url):
    assert "pipeline lock: free" in report(catalogue_db_url)


def test_db_health_does_not_wait_for_a_locked_table(catalogue_db, catalogue_db_url):
    with connect(catalogue_db_url) as locker:
        locker.execute("lock table public_figures in access exclusive mode")
        text = report(catalogue_db_url)
        locker.rollback()
    assert "lock wait" in text


def test_blocked_session_is_listed_with_masked_query(catalogue_db, catalogue_db_url):
    with connect(catalogue_db_url) as locker, connect(catalogue_db_url) as waiter:
        locker.execute("lock table source in access exclusive mode")
        waiter.execute("set statement_timeout = 3000")
        t = threading.Thread(target=lambda: _quietly(waiter, "select * from source where code = 'slub'"))
        t.start()
        try:
            for _ in range(50):
                if locker.execute("select count(*) n from pg_locks where not granted").fetchone()["n"]:
                    break
                time.sleep(0.05)
            text = report(catalogue_db_url)
        finally:
            locker.rollback()
            t.join()
    assert "where code = ?" in text and "'slub'" not in text
    assert "| source | AccessShareLock |" in text


def _quietly(conn, sql):
    try:
        conn.execute(sql)
    except psycopg.Error:
        pass
    conn.rollback()


def test_db_health_reports_unreachable_database(monkeypatch, capsys):
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", "postgresql://u:secret@127.0.0.1:1/x")
    assert jobs.main(["db-health"]) == 0
    out = capsys.readouterr().out
    assert "could not connect" in out
    assert out.rstrip().endswith("db-health end")


def test_db_health_reports_missing_database_url(monkeypatch, capsys):
    monkeypatch.delenv("CATALOGUE_DATABASE_URL", raising=False)
    assert jobs.main(["db-health"]) == 0
    out = capsys.readouterr().out
    assert "could not connect" in out and "CATALOGUE_DATABASE_URL" in out
    assert out.rstrip().endswith("db-health end")


def test_time_budget_skips_remaining_sections(catalogue_db, catalogue_db_url):
    assert "skipped: time budget used" in report(catalogue_db_url, budget_s=0)


def test_empty_figures_snapshot_is_not_computed_live(catalogue_db, catalogue_db_url):
    # public_figures is empty in the test database; the report must say so instead of
    # computing the figures live (which lifts the statement timeout).
    assert "no stored figures" in report(catalogue_db_url)

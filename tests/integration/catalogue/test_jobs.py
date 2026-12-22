"""The job entry point (python -m catalogue.jobs) against the test database.

Blob Storage is replaced by an in-memory client serving tests/fixtures/catalogue
under the harvest folder 2026-11-30/.
"""

from pathlib import Path

import pytest

from catalogue import jobs
from catalogue.db import connect, pipeline_lock
from tests.fake_blob import FakeClient

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "catalogue"


@pytest.fixture
def fake_harvest(monkeypatch):
    harvest = FakeClient({f"2026-11-30/{p.name}": p.read_bytes() for p in FIXTURES.iterdir()
                          if p.suffix in (".json", ".jsonl")})
    cache = FakeClient({})
    clients = {"harvest": harvest, "wikidata-cache": cache}
    monkeypatch.setattr("catalogue.harvest_store.container_client", lambda name: clients[name])
    harvest.cache = cache
    return harvest


def _load_slub(conn) -> None:
    """The SLUB fixtures with persons resolved, as a build leaves them (its credits link to persons)."""
    from catalogue.importers import slub
    from catalogue.importers.flow import run_import
    from catalogue.persons import create_persons_from_hints, resolve_credits
    run_import(conn, slub, slub.read(FIXTURES), complete=False)
    create_persons_from_hints(conn)
    resolve_credits(conn)
    conn.commit()


def _rows(conn, table: str) -> int:
    conn.rollback()   # see the jobs' commits
    return conn.execute(f"select count(*) n from {table}").fetchone()["n"]


def test_unknown_command_is_rejected(catalogue_db):
    with pytest.raises(SystemExit):
        jobs.main(["import", "slub", "2026-11-30"])


def test_every_command_parses():
    for command in ("migrate", "fetch-authorities", "fetch-gnd-works", "fetch-gnd-persons", "figures", "prerender", "db-health"):
        assert jobs._parser().parse_args([command]).command == command
    args = jobs._parser().parse_args(["rebuild", "--build", "2", "--harvest", "2026-11-30", "--until", "B1"])
    assert (args.build, args.harvest, args.until, args.resume) == (2, "2026-11-30", "B1", False)


def test_migrate_job_succeeds_on_current_schema(catalogue_db):
    assert jobs.main(["migrate"]) == 0


def test_migrate_job_commits_what_it_applies(catalogue_db, _catalogue_schema):
    # Regression: the job applied the migrations inside the pipeline lock, whose
    # exit rolls back; the migrations ran as savepoints of one open transaction
    # and were rolled back, while the job reported them as applied.
    catalogue_db.execute("alter table person drop column name_source")
    catalogue_db.execute("delete from schema_migrations where filename = '008_person_name_source.sql'")
    catalogue_db.commit()
    assert jobs.main(["migrate"]) == 0
    with connect(_catalogue_schema) as fresh:
        assert fresh.execute("select count(*) n from schema_migrations"
                             " where filename = '008_person_name_source.sql'").fetchone()["n"] == 1
        assert fresh.execute("select count(*) n from information_schema.columns"
                             " where table_schema = current_schema() and table_name = 'person'"
                             " and column_name = 'name_source'").fetchone()["n"] == 1


def test_migrate_job_waits_for_no_running_job(catalogue_db):
    # Spec 5.4: every job command that writes holds the pipeline lock, so a
    # migration never changes the schema under a running job.
    with pipeline_lock(catalogue_db):
        assert jobs.main(["migrate"]) != 0


def test_azure_sdk_logs_only_warnings(catalogue_db):
    # The SDK logs every download chunk with all headers at INFO; that would
    # bury the job's own lines in the job log.
    import logging
    jobs.main(["migrate"])
    assert logging.getLogger("azure").level == logging.WARNING


def test_fetch_job_passes_kinds_and_limit(catalogue_db, fake_harvest, monkeypatch):
    calls = []

    def fake_run_fetch(client, folder, steps, limit, conn=None):
        calls.append((client, list(steps), limit))
        return {}

    monkeypatch.setattr("catalogue.authorities.__main__.run_fetch", fake_run_fetch)
    # az containerapp job start --args cannot pass "--kinds" as its own value
    # (az would read it as its own option), so run_job.sh passes the whole
    # command line as one string.
    assert jobs.main(["fetch-authorities --kinds gnd names --limit 10"]) == 0
    assert jobs.main(["fetch-authorities"]) == 0
    assert [(c[1], c[2]) for c in calls] == [(["gnd", "names"], 10),
                                             (["gnd", "bnf", "isni", "discogs", "sbn", "names", "labels",
                                              "profiles", "genders"], None)]
    assert calls[0][0] is fake_harvest.cache


def _gnd_snapshot_blobs(tmp_path):
    from catalogue.works import snapshot
    from tests.works_helpers import write_snapshot
    write_snapshot(tmp_path)
    return {snapshot.PREFIX + name: (tmp_path / name).read_bytes()
            for name in (snapshot.SNAPSHOT_FILE, snapshot.MARKER_FILE)}


def test_fetch_gnd_works_job_uploads_snapshot(catalogue_db, fake_harvest, monkeypatch, tmp_path):
    blobs = _gnd_snapshot_blobs(tmp_path)

    def fake_fetch(dest):
        for name, data in blobs.items():
            (dest / name.split("/")[-1]).write_bytes(data)
        return 11

    monkeypatch.setattr("catalogue.works.snapshot.fetch_gnd", fake_fetch)
    assert jobs.main(["fetch-gnd-works"]) == 0
    assert sorted(fake_harvest.cache.uploaded) == sorted(blobs)


def test_fetch_gnd_persons_job_uploads_snapshot(catalogue_db, fake_harvest, monkeypatch):
    from catalogue.gnd_snapshots import PERSONS

    def fake_fetch(spec, dest):
        (dest / spec.file).write_bytes(b"x")
        (dest / spec.marker).write_text("{}")
        return 1

    monkeypatch.setattr("catalogue.gnd_snapshots.fetch", fake_fetch)
    assert jobs.main(["fetch-gnd-persons"]) == 0
    assert sorted(fake_harvest.cache.uploaded) == sorted([PERSONS.prefix + PERSONS.file, PERSONS.prefix + PERSONS.marker])


def test_figures_job_refreshes_the_snapshot(catalogue_db):
    _load_slub(catalogue_db)
    catalogue_db.execute("delete from person_figures")
    catalogue_db.commit()
    assert jobs.main(["figures"]) == 0
    assert _rows(catalogue_db, "person_figures") > 0
    with pipeline_lock(catalogue_db):   # released by the job
        pass


# Page cache (#111): the prerender job renders the heaviest pages into page_cache.

def test_prerender_job_runs_under_lock(catalogue_db, monkeypatch):
    from catalogue import prerender

    monkeypatch.setattr(prerender, "MIN_CREDITS", 1)
    monkeypatch.setenv("CATALOGUE_LANGUAGES", "en")
    _load_slub(catalogue_db)
    assert jobs.main(["figures"]) == 0
    assert jobs.main(["prerender", "--limit", "2"]) == 0
    assert _rows(catalogue_db, "page_cache") == 2
    with pipeline_lock(catalogue_db):   # released by the job
        pass
    with pipeline_lock(catalogue_db):
        assert jobs.main(["prerender"]) == 1   # lock held by another run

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


def test_import_job_imports_and_resolves(catalogue_db, fake_harvest):
    assert jobs.main(["import", "slub", "2026-11-30", "--complete"]) == 0
    catalogue_db.rollback()
    assert catalogue_db.execute(
        "select count(*) n from mention_person where person_id is not null").fetchone()["n"] > 0


def test_import_partial_download_imports_nothing(catalogue_db, fake_harvest):
    fake_harvest.fail_on("slub_persons.jsonl")
    assert jobs.main(["import", "slub", "2026-11-30", "--complete"]) != 0
    catalogue_db.rollback()
    assert catalogue_db.execute("select count(*) n from import_run").fetchone()["n"] == 0


def test_import_missing_harvest_date_fails(catalogue_db, fake_harvest):
    assert jobs.main(["import", "dnb", "2026-12-24"]) != 0
    catalogue_db.rollback()
    assert catalogue_db.execute("select count(*) n from import_run").fetchone()["n"] == 0


def test_import_holds_pipeline_lock(catalogue_db, fake_harvest):
    with pipeline_lock(catalogue_db):
        assert jobs.main(["import", "slub", "2026-11-30"]) != 0
    catalogue_db.rollback()
    assert catalogue_db.execute("select count(*) n from import_run").fetchone()["n"] == 0


def test_arguments_as_one_string_are_split(catalogue_db, fake_harvest):
    # az containerapp job start --args cannot pass "--complete" as its own
    # value (az would read it as its own option), so run_job.sh passes the
    # whole command line as one string.
    assert jobs.main(["import slub 2026-11-30 --complete"]) == 0
    catalogue_db.rollback()
    assert catalogue_db.execute("select count(*) n from import_run").fetchone()["n"] == 1


def test_unknown_source_is_rejected(catalogue_db):
    with pytest.raises(SystemExit):
        jobs.main(["import", "nope", "2026-11-30"])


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


def test_migrate_job_waits_for_no_running_import(catalogue_db):
    # Spec 5.4: every job command holds the pipeline lock, so a migration
    # never changes the schema under a running import.
    with pipeline_lock(catalogue_db):
        assert jobs.main(["migrate"]) != 0


def test_persons_and_renormalize_jobs_run(catalogue_db, fake_harvest):
    assert jobs.main(["import", "dnb", "2026-11-30", "--complete"]) == 0
    assert jobs.main(["persons"]) == 0
    assert jobs.main(["renormalize"]) == 0


def test_renormalize_job_dry_run_writes_nothing(catalogue_db, fake_harvest):
    assert jobs.main(["import", "dnb", "2026-11-30", "--complete"]) == 0
    catalogue_db.execute("update mention set normalizer_version = 'old'")
    catalogue_db.commit()
    assert jobs.main(["renormalize", "--dry-run", "--limit", "5", "--batch-size", "2"]) == 0
    n = catalogue_db.execute("select count(*) n from mention where normalizer_version <> 'old'").fetchone()["n"]
    assert n == 0



def test_azure_sdk_logs_only_warnings(catalogue_db):
    # The SDK logs every download chunk with all headers at INFO; that would
    # bury the job's own lines in the job log.
    import logging
    jobs.main(["migrate"])
    assert logging.getLogger("azure").level == logging.WARNING


def test_jobs_rederive_command_parses(catalogue_db, fake_harvest):
    assert jobs.main(["import", "dnb", "2026-11-30", "--complete"]) == 0
    assert jobs._parser().parse_args(["rederive-credits", "dnb"]).sources == ["dnb"]
    assert jobs._parser().parse_args(["rederive-credits", "dnb", "discogs"]).sources == ["dnb", "discogs"]
    assert jobs.main(["rederive-credits", "dnb"]) == 0
    assert jobs.main(["rederive-credits dnb discogs"]) == 0
    with pytest.raises(SystemExit):
        jobs.main(["rederive-credits", "slub"])


def test_wikidata_job_downloads_store_and_uploads_nothing(catalogue_db, fake_harvest, monkeypatch):
    fake_harvest.cache.blobs["authorities/gnd-names.json"] = b'{"1": {"v": "One", "at": "2026-12-03"}}'
    fake_harvest.cache.blobs["gnd/old.json"] = b"{}"
    seen = {}

    def fake_main(store_dir):
        seen["files"] = sorted(p.name for p in store_dir.iterdir())
        (store_dir / "gnd-names.json").write_bytes(b"{}")

    monkeypatch.setattr("catalogue.wikidata.main", fake_main)
    assert jobs.main(["wikidata"]) == 0
    assert seen["files"] == ["gnd-names.json"]
    assert fake_harvest.cache.uploaded == []


def test_person_names_job_downloads_store_and_uploads_nothing(catalogue_db, fake_harvest, monkeypatch):
    fake_harvest.cache.blobs["authorities/wikidata-labels.json"] = b'{"Q1": {"v": "L", "at": "2026-12-03"}}'
    fake_harvest.cache.blobs["person-names/gnd-names.json"] = b"{}"
    seen = {}

    def fake_main(store_dir):
        seen["files"] = sorted(p.name for p in store_dir.iterdir())

    monkeypatch.setattr("catalogue.person_names.main", fake_main)
    assert jobs.main(["person-names"]) == 0
    assert seen["files"] == ["wikidata-labels.json"]
    assert fake_harvest.cache.uploaded == []


def test_fetch_job_passes_kinds_and_limit(catalogue_db, fake_harvest, monkeypatch):
    calls = []

    def fake_run_fetch(client, folder, steps, limit, conn=None):
        calls.append((client, list(steps), limit))
        return {}

    monkeypatch.setattr("catalogue.authorities.__main__.run_fetch", fake_run_fetch)
    assert jobs.main(["fetch-authorities --kinds gnd names --limit 10"]) == 0
    assert jobs.main(["fetch-authorities"]) == 0
    assert [(c[1], c[2]) for c in calls] == [(["gnd", "names"], 10),
                                             (["gnd", "bnf", "isni", "discogs", "sbn", "names", "labels"], None)]
    assert calls[0][0] is fake_harvest.cache


def test_backfill_discs_job_runs(catalogue_db, fake_harvest):
    assert jobs.main(["import", "dnb", "2026-11-30", "--complete"]) == 0
    # State right after migration 009 on old data: no discs, snapshot column at its default 0.
    catalogue_db.execute("update source_record set disc_id = null")
    catalogue_db.execute("update public_figures set discs = 0")
    catalogue_db.commit()
    assert jobs.main(["backfill-discs"]) == 0
    assert catalogue_db.execute("select count(*) n from source_record where disc_id is null").fetchone()["n"] == 0
    from catalogue.figures import stored_figures
    catalogue_db.rollback()   # see the job's commits
    assert stored_figures(catalogue_db)[None]["discs"] > 0   # start page counts discs right away


def test_catalog_keys_job_runs(catalogue_db, fake_harvest):
    assert jobs.main(["import", "dnb", "2026-11-30", "--complete"]) == 0
    catalogue_db.execute("delete from record_issue")
    catalogue_db.execute("update source_record set issues_version = null")
    catalogue_db.commit()
    assert jobs.main(["catalog-keys"]) == 0
    catalogue_db.rollback()   # see the job's commits
    assert catalogue_db.execute("select count(*) n from source_record where issues_version is null").fetchone()["n"] == 0
    assert catalogue_db.execute("select count(*) n from record_issue").fetchone()["n"] > 0


def test_disc_candidates_job_runs(catalogue_db, fake_harvest, capsys):
    assert jobs.main(["import", "dnb", "2026-11-30", "--complete"]) == 0
    assert jobs.main(["disc-candidates"]) == 0
    assert "# Disc candidates" in capsys.readouterr().out


def _gnd_snapshot_blobs(tmp_path):
    from catalogue.works import snapshot
    from tests.works_helpers import write_snapshot
    write_snapshot(tmp_path)
    return {snapshot.PREFIX + name: (tmp_path / name).read_bytes()
            for name in (snapshot.SNAPSHOT_FILE, snapshot.MARKER_FILE)}


def test_work_commands_parse():
    for command in ("fetch-gnd-works", "load-works", "build-works"):
        assert jobs._parser().parse_args([command]).command == command
    assert jobs._parser().parse_args(["build-works", "--sample", "100", "--dry-run"]).dry_run


def test_fetch_gnd_works_job_uploads_snapshot(catalogue_db, fake_harvest, monkeypatch, tmp_path):
    blobs = _gnd_snapshot_blobs(tmp_path)

    def fake_fetch(dest):
        for name, data in blobs.items():
            (dest / name.split("/")[-1]).write_bytes(data)
        return 11

    monkeypatch.setattr("catalogue.works.snapshot.fetch_gnd", fake_fetch)
    assert jobs.main(["fetch-gnd-works"]) == 0
    assert sorted(fake_harvest.cache.uploaded) == sorted(blobs)


def test_load_and_build_works_jobs_run(catalogue_db, fake_harvest, tmp_path):
    for name, data in _gnd_snapshot_blobs(tmp_path).items():
        fake_harvest.cache.touch(name, data)
    assert jobs.main(["import", "dnb", "2026-11-30", "--complete"]) == 0
    assert jobs.main(["load-works"]) == 0
    assert jobs.main(["build-works"]) == 0
    catalogue_db.rollback()   # see the jobs' commits
    assert catalogue_db.execute("select count(*) n from work where origin = 'gnd'").fetchone()["n"] == 10
    assert catalogue_db.execute("select count(*) n from mention_work_state").fetchone()["n"] > 0
    with pipeline_lock(catalogue_db):    # released by both jobs
        pass


def test_load_works_without_snapshot_fails(catalogue_db, fake_harvest):
    assert jobs.main(["load-works"]) == 1


def test_jobs_merge_discs_command():
    args = jobs._parser().parse_args(["merge-discs", "--dry-run", "--limit", "5"])
    assert (args.dry_run, args.limit) == (True, 5)
    assert jobs._parser().parse_args(["merge-discs"]).dry_run is False


def test_merge_discs_limit_zero_needs_dry_run(catalogue_db):
    with pytest.raises(SystemExit):
        jobs.main(["merge-discs", "--limit", "0"])


def test_jobs_merge_recordings_command():
    args = jobs._parser().parse_args(["merge-recordings", "--dry-run", "--limit", "5", "--batch-size", "7"])
    assert (args.dry_run, args.limit, args.batch_size) == (True, 5, 7)
    assert jobs._parser().parse_args(["merge-recordings"]).dry_run is False


def test_merge_recordings_limit_needs_dry_run(catalogue_db):
    with pytest.raises(SystemExit):
        jobs.main(["merge-recordings", "--limit", "0"])


def test_merge_recordings_job_runs(catalogue_db, fake_harvest):
    assert jobs.main(["import", "dnb", "2026-11-30", "--complete"]) == 0
    assert jobs.main(["merge-recordings", "--dry-run", "--limit", "10"]) == 0
    assert jobs.main(["merge-recordings", "--batch-size", "2"]) == 0


# Search figures (#98): every job that changes person or work links ends with the refresh.

def _rows(conn, table: str) -> int:
    conn.rollback()   # see the jobs' commits
    return conn.execute(f"select count(*) n from {table}").fetchone()["n"]


def _import_without_search_figures(conn, source: str = "slub") -> None:
    """Import a source (slub: its fixture credits link to persons) and empty the search figures."""
    assert jobs.main(["import", source, "2026-11-30", "--complete"]) == 0
    conn.rollback()
    conn.execute("delete from person_figures")
    conn.execute("delete from work_figures")
    conn.commit()


def test_figures_job_refreshes_the_snapshot(catalogue_db, fake_harvest):
    _import_without_search_figures(catalogue_db)
    assert jobs.main(["figures"]) == 0
    assert _rows(catalogue_db, "person_figures") > 0
    with pipeline_lock(catalogue_db):   # released by the job
        pass


def test_persons_job_refreshes_figures(catalogue_db, fake_harvest):
    _import_without_search_figures(catalogue_db)
    assert jobs.main(["persons"]) == 0
    assert _rows(catalogue_db, "person_figures") > 0


def test_person_names_refreshes_figures(catalogue_db, fake_harvest, monkeypatch, tmp_path):
    from catalogue import person_names
    _import_without_search_figures(catalogue_db)
    monkeypatch.setattr(person_names, "open_store", lambda *_args: None)
    monkeypatch.setattr(person_names, "refresh_person_names", lambda _conn, _store, stats: stats.update(
        dnb=0, lobid=0, wikidata=0, none=0, changed=0, unchanged=0, not_in_store=0))
    person_names.main(tmp_path)
    assert _rows(catalogue_db, "person_figures") > 0


def test_wikidata_merge_refreshes_figures(catalogue_db, fake_harvest, monkeypatch, tmp_path):
    # wikidata merges persons (merge_persons moves the credits to the kept person): the kept
    # person, without credits of its own before, must get them in the snapshot.
    from catalogue import wikidata
    from catalogue.persons import merge_persons
    _import_without_search_figures(catalogue_db)
    credited = catalogue_db.execute("select person_id from mention_person where person_id is not null"
                                    " limit 1").fetchone()["person_id"]
    keep = catalogue_db.execute("insert into person (name) values ('Kept') returning id").fetchone()["id"]
    catalogue_db.commit()
    assert jobs.main(["figures"]) == 0

    def fake_apply(conn, _store):
        merge_persons(conn, keep, credited)
        return {"rows": 0, "updated": 0, "merged": 1, "conflicts": 0, "missing": {}, "ambiguous": []}

    monkeypatch.setattr(wikidata, "open_store", lambda *_args: None)
    monkeypatch.setattr(wikidata, "apply_from_store", fake_apply)
    wikidata.main(tmp_path)
    catalogue_db.rollback()
    assert catalogue_db.execute("select public_credits from person_figures where person_id = %s",
                                (keep,)).fetchone() is not None


def test_build_works_refreshes_figures_unless_dry_run(catalogue_db, fake_harvest, tmp_path):
    from catalogue.works import build
    for name, data in _gnd_snapshot_blobs(tmp_path).items():
        fake_harvest.cache.touch(name, data)
    _import_without_search_figures(catalogue_db, "dnb")   # the works snapshot matches DNB sides
    assert jobs.main(["load-works"]) == 0
    build.main(["--dry-run"])
    assert _rows(catalogue_db, "work_figures") == 0
    build.main([])
    assert _rows(catalogue_db, "work_figures") > 0


def test_load_works_refreshes_figures(catalogue_db, fake_harvest, tmp_path):
    for name, data in _gnd_snapshot_blobs(tmp_path).items():
        fake_harvest.cache.touch(name, data)
    _import_without_search_figures(catalogue_db)
    catalogue_db.execute("delete from public_figures")
    catalogue_db.commit()
    assert jobs.main(["load-works"]) == 0
    assert _rows(catalogue_db, "public_figures") > 0


# Page cache (#111): the prerender job renders the heaviest pages into page_cache.

def test_prerender_job_runs_under_lock(catalogue_db, fake_harvest, monkeypatch):
    from catalogue import prerender

    monkeypatch.setattr(prerender, "MIN_CREDITS", 1)
    monkeypatch.setenv("CATALOGUE_LANGUAGES", "en")
    _import_without_search_figures(catalogue_db)
    assert jobs.main(["figures"]) == 0
    assert jobs.main(["prerender", "--limit", "2"]) == 0
    assert _rows(catalogue_db, "page_cache") == 2
    with pipeline_lock(catalogue_db):   # released by the job
        pass
    with pipeline_lock(catalogue_db):
        assert jobs.main(["prerender"]) == 1   # lock held by another run


def test_jobs_rederive_sides_command():
    args = jobs._parser().parse_args(["rederive-sides", "--dry-run", "--limit", "5", "--batch-size", "7"])
    assert (args.dry_run, args.limit, args.batch_size) == (True, 5, 7)
    args = jobs._parser().parse_args(["rederive-sides"])
    assert (args.dry_run, args.limit, args.batch_size) == (False, None, 1000)


def test_rederive_sides_job_runs(catalogue_db, fake_harvest):
    assert jobs.main(["import", "discogs", "2026-11-30", "--complete"]) == 0
    assert jobs.main(["rederive-sides", "--dry-run", "--limit", "10"]) == 0
    assert jobs.main(["rederive-sides", "--batch-size", "2"]) == 0
    with pipeline_lock(catalogue_db):   # released by the job
        pass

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
                             " where table_name = 'person' and column_name = 'name_source'").fetchone()["n"] == 1


def test_migrate_job_waits_for_no_running_import(catalogue_db):
    # Spec 5.4: every job command holds the pipeline lock, so a migration
    # never changes the schema under a running import.
    with pipeline_lock(catalogue_db):
        assert jobs.main(["migrate"]) != 0


def test_persons_and_renormalize_jobs_run(catalogue_db, fake_harvest):
    assert jobs.main(["import", "dnb", "2026-11-30", "--complete"]) == 0
    assert jobs.main(["persons"]) == 0
    assert jobs.main(["renormalize"]) == 0


def test_wikidata_job_syncs_the_cache_both_ways(catalogue_db, fake_harvest, monkeypatch):
    fake_harvest.cache.blobs["gnd/old.json"] = b"{}"
    seen = {}

    def fake_lookup(cache_dir):
        seen["had_old"] = (cache_dir / "gnd" / "old.json").exists()
        (cache_dir / "gnd" / "new.json").write_bytes(b"{}")

    monkeypatch.setattr("catalogue.wikidata.main", fake_lookup)
    assert jobs.main(["wikidata"]) == 0
    assert seen["had_old"] is True
    assert fake_harvest.cache.uploaded == ["gnd/new.json"]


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


def test_person_names_job_syncs_only_its_folder(catalogue_db, fake_harvest, monkeypatch):
    # Before the first run with the map file: the per-ID files are fetched, to be taken into the map.
    fake_harvest.cache.blobs["person-names/gnd-1.json"] = b"{}"
    fake_harvest.cache.blobs["gnd/other.json"] = b"{}"
    seen = {}

    def fake_main(cache_dir):
        seen["had_old"] = (cache_dir / "gnd-1.json").exists()
        seen["other"] = (cache_dir.parent / "gnd" / "other.json").exists()
        (cache_dir / "gnd-names.json").write_bytes(b'{"1": null}')
        (cache_dir / "labels-a.json").write_bytes(b"{}")

    monkeypatch.setattr("catalogue.person_names.main", fake_main)
    assert jobs.main(["person-names"]) == 0
    assert seen == {"had_old": True, "other": False}
    assert fake_harvest.cache.uploaded == ["person-names/gnd-names.json", "person-names/labels-a.json"]


def test_person_names_job_with_the_map_skips_per_id_files_and_replaces_the_map(catalogue_db, fake_harvest,
                                                                              monkeypatch):
    for name, data in (("gnd-1.json", b"{}"), ("gnd-names.json", b'{"1": null}'), ("labels-a.json", b"{}")):
        fake_harvest.cache.blobs["person-names/" + name] = data
    seen = {}

    def fake_main(cache_dir):
        seen["files"] = sorted(p.name for p in cache_dir.iterdir())
        (cache_dir / "gnd-names.json").write_bytes(b'{"1": null, "2": "Two"}')

    monkeypatch.setattr("catalogue.person_names.main", fake_main)
    assert jobs.main(["person-names"]) == 0
    assert seen["files"] == ["gnd-names.json", "labels-a.json"]
    assert fake_harvest.cache.uploaded == ["person-names/gnd-names.json"]
    assert fake_harvest.cache.blobs["person-names/gnd-names.json"] == b'{"1": null, "2": "Two"}'


def test_wikidata_job_ignores_person_names_blobs(catalogue_db, fake_harvest, monkeypatch):
    fake_harvest.cache.blobs["person-names/gnd-1.json"] = b"{}"
    seen = {}

    def fake_lookup(cache_dir):
        seen["person_names"] = (cache_dir / "person-names").exists()
        (cache_dir / "person-names").mkdir()
        (cache_dir / "person-names" / "local.json").write_bytes(b"{}")

    monkeypatch.setattr("catalogue.wikidata.main", fake_lookup)
    assert jobs.main(["wikidata"]) == 0
    assert seen["person_names"] is False
    assert fake_harvest.cache.uploaded == []

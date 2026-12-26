"""The rebuild as a pipeline job: inputs from (fake) Blob Storage, split executions, the export."""

import csv
import gzip
import io
from pathlib import Path

import pytest

from catalogue import jobs
from rebuild import job
from rebuild.build import STEPS
from rebuild.state import finish_step, start_step
from rebuild.db import connect_build
from rebuild.snapshot import KINDS, snapshot
from tests.catalogue_helpers import FIXTURES
from tests.fake_blob import FakeClient
from tests.rebuild_helpers import write_persons_snapshot
from tests.works_helpers import GND_LINES, write_snapshot

DATE = "2026-11-30"


@pytest.fixture
def clients(fixture_store, tmp_path, monkeypatch):
    """The harvest container (the fixtures under DATE/) and the store container (authority store,
    works snapshot, an empty persons snapshot), as the job's container_client returns them."""
    harvest = FakeClient({f"{DATE}/{p.name}": p.read_bytes() for p in FIXTURES.iterdir()
                          if p.suffix in (".json", ".jsonl")})
    works = write_snapshot(tmp_path / "works-src", GND_LINES).parent
    persons = write_persons_snapshot(tmp_path / "persons-src").parent
    store = FakeClient({**{f"authorities/{p.name}": p.read_bytes() for p in fixture_store.iterdir() if p.is_file()},
                        **{f"works/{p.name}": p.read_bytes() for p in works.iterdir()},
                        **{f"persons/{p.name}": p.read_bytes() for p in persons.iterdir()}})
    by_name = {"harvest": harvest, "wikidata-cache": store}
    monkeypatch.setattr("catalogue.harvest_store.container_client", lambda name: by_name[name])
    return harvest, store


def test_sbn_may_have_its_own_harvest_date():
    assert job.harvest_dates(DATE) == {code: DATE for code in ("slub", "dnb", "bnf", "discogs", "sbn")}
    assert job.harvest_dates(DATE, "2026-12-13")["sbn"] == "2026-12-13"
    assert job.harvest_dates(DATE, "2026-12-13")["dnb"] == DATE


def test_a_split_job_build_downloads_the_harvests_once_and_goes_live_at_the_end(rebuild_url, clients, tmp_path):
    harvest, store = clients
    first = job.run_build(1, job.harvest_dates(DATE), harvest, store, tmp_path / "exec1", until="B1",
                          url=rebuild_url)
    assert set(first["steps"]) == {"read", "A", "A2", "B1"} and first["swap_s"] is None
    assert first["steps"]["A"]["rows"] > 0
    downloads = len(harvest.downloaded)
    rest = job.run_build(1, job.harvest_dates(DATE), harvest, store, tmp_path / "exec2", resume=True,
                         url=rebuild_url)
    assert set(rest["steps"]) == set(STEPS[STEPS.index("B2"):]) and rest["swap_s"] is not None
    assert len(harvest.downloaded) == downloads   # stage A was done: no harvest read again
    assert job.live_build(rebuild_url) == 1


def test_the_job_command_builds_and_exports_the_live_build(rebuild_url, clients, monkeypatch):
    harvest, store = clients
    monkeypatch.setenv("APP_ENV", "staging")
    assert jobs.main(["rebuild", "--build", "3", "--harvest", DATE, "--until", "B2"]) == 0
    assert jobs.main(["rebuild-export", "--build", "3"]) == 1   # not live yet
    assert jobs.main([f"rebuild --build 3 --harvest {DATE} --resume"]) == 0
    assert jobs.main(["rebuild-export", "--build", "3"]) == 0
    with connect_build("live", rebuild_url) as conn:
        built = snapshot(conn)
    for kind in KINDS:
        data = store.blobs[f"rebuild/staging/build-3/{kind}.csv.gz"]
        rows = list(csv.DictReader(io.StringIO(gzip.decompress(data).decode("utf-8"))))
        assert rows and set(rows[0]) == {"member", "grp", "method"}
        assert {r["member"] for r in rows} == set(built.groups[kind])
    assert jobs.main(["rebuild-export", "--build", "3"]) == 1   # an export is never overwritten


def test_a_missing_harvest_stops_the_job_before_any_build(rebuild_url, clients):
    assert jobs.main(["rebuild", "--build", "1", "--harvest", "2026-12-24"]) == 1
    with connect_build("core", rebuild_url) as conn:
        assert conn.execute("select to_regclass('core.build_state') t").fetchone()["t"] is None or \
            conn.execute("select count(*) n from core.build_state").fetchone()["n"] == 0


def test_export_files_hold_the_snapshot_queries(rebuild_url, clients, tmp_path):
    harvest, store = clients
    job.run_build(1, job.harvest_dates(DATE), harvest, store, tmp_path / "exec", url=rebuild_url)
    files = job.export(rebuild_url, tmp_path / "export")
    assert set(files) == set(KINDS) and all(Path(f).stat().st_size > 0 for f in files.values())


def test_a_missing_persons_snapshot_stops_the_job_before_any_download(rebuild_url, clients):
    # #322: a full build does not skip B2's name match for a missing input
    from catalogue.gnd_snapshots import PERSONS
    harvest, store = clients
    del store.blobs[PERSONS.prefix + PERSONS.marker]
    assert jobs.main(["rebuild", "--build", "1", "--harvest", DATE]) == 1
    assert harvest.downloaded == []


def test_references_with_a_persons_snapshot(clients, tmp_path):
    from catalogue.gnd_snapshots import PERSONS
    _harvest, store = clients
    _store, works, persons = job.download_references(store, tmp_path / "refs")
    assert works.exists() and persons == tmp_path / "refs" / "persons" / PERSONS.file and persons.exists()


def test_a_build_that_recorded_the_old_prerender_step_still_counts_as_live(rebuild_url):
    with connect_build("core", rebuild_url) as conn:
        for step in (*STEPS, "prerender"):
            finish_step(conn, start_step(conn, step, "all@7"), 0, "done")
    assert job.live_build(rebuild_url) == 7


def test_a_build_from_before_a_new_step_still_counts_as_live(rebuild_url):      # A2 came with #278
    with connect_build("core", rebuild_url) as conn:
        for step in STEPS:
            if step != "A2":
                finish_step(conn, start_step(conn, step, "all@7"), 0, "done")
            if step != STEPS[-1]:
                finish_step(conn, start_step(conn, step, "all@8"), 0, "done")
    assert "A2" in STEPS and job.live_build(rebuild_url) == 7

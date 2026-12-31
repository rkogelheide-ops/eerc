import tempfile
from pathlib import Path

import pytest
from tests.rebuild_helpers import IMPORTERS, fixture_sources

from catalogue import jobs
from rebuild import build as build_module
from rebuild.build import STEPS, build
from rebuild.compare import compare, unexplained
from rebuild.db import connect_build, create_build_schema
from rebuild.samples import write_sample
from rebuild.snapshot import snapshot
from rebuild.stage_c import carry_over, run_figures
from rebuild.state import done_steps
from tests.rebuild.known_deviations import KNOWN_DEVIATIONS
from tests.rebuild_helpers import fixture_dirs, write_persons_snapshot
from tests.works_helpers import GND_LINES, write_snapshot


def _inputs(tmp: Path) -> tuple[Path, Path]:
    keys = {f"{code}:{r.external_id}" for code, records in fixture_sources().items() for r in records}
    sample = tmp / "fixtures.txt"
    write_sample(sample, keys)
    return sample, write_snapshot(tmp / "works", GND_LINES)


def test_full_build_on_fixtures_has_no_unexplained_deviation(rebuild_url, today_snapshot, fixture_store, tmp_path):
    sample, works = _inputs(tmp_path)
    result = build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works)
    with connect_build("live", rebuild_url) as conn:
        built = snapshot(conn)
    c = compare(today_snapshot, built)
    assert unexplained(c.deviations, KNOWN_DEVIATIONS) == []
    assert set(result["steps"]) == set(STEPS) and "seconds" in result["steps"]["A"]
    assert STEPS[:2] == ("read", "A") and result["steps"]["read"]["rows"] == result["steps"]["A"]["rows"]
    with connect_build("live", rebuild_url) as conn:
        built = {r["indexname"] for r in conn.execute("select indexname from pg_indexes where schemaname = 'live'")}
    fresh = create_build_schema(rebuild_url, 99)
    with connect_build(fresh, rebuild_url) as conn:
        wanted = {r["indexname"] for r in conn.execute("select indexname from pg_indexes where schemaname = %s",
                                                       (fresh,))}
    assert built == wanted   # the deferred GIN indexes are back once the build is live


def test_build_resumes_after_a_failed_step(rebuild_url, fixture_store, tmp_path, monkeypatch):
    sample, works = _inputs(tmp_path)
    real, calls = build_module.run_works, []

    def failing(conn, path):
        calls.append("works")
        if len(calls) == 1:
            raise RuntimeError("works failed")
        return real(conn, path)

    monkeypatch.setattr(build_module, "run_works", failing)
    with pytest.raises(RuntimeError):
        build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works)
    with connect_build("core", rebuild_url) as conn:
        assert done_steps(conn, f"{sample.stem}@1") == {"read", "A", "A2", "B1", "B2", "B2b"}
    result = build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works, resume=True)
    assert set(result["steps"]) == set(STEPS[STEPS.index("B3"):]) and len(calls) == 2


def test_withdrawn_records_and_unpublished_sources_stay_out_of_figures(rebuild_url, fixture_store, tmp_path):
    from tests.rebuild_helpers import build_through
    schema = build_through(rebuild_url, "b5", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        run_figures(conn)
        before = conn.execute("select statements from public_figures where source_id is null").fetchone()["statements"]
        conn.execute("update source set publishable = false where code = 'bnf'")
        conn.execute("update source_record set withdrawn_at = now() where id = (select min(r.id)"
                     " from source_record r join source s on s.id = r.source_id where s.code = 'dnb')")
        hidden = conn.execute(
            "select count(*) n from mention m join source_record r on r.id = m.source_record_id"
            " join source s on s.id = r.source_id where s.code = 'bnf' or r.withdrawn_at is not null").fetchone()["n"]
        run_figures(conn)
        after = conn.execute("select statements from public_figures where source_id is null").fetchone()["statements"]
    assert hidden > 0 and after == before - hidden


def test_carry_over_finds_every_id_of_an_identical_build(today_snapshot):
    assert set(carry_over(today_snapshot, today_snapshot).values()) == {1.0}


def test_the_sbn_harvest_folder_can_be_chosen():
    from rebuild.build import data_dirs
    dirs = data_dirs(Path("/data"), sbn=Path("/data/sbn/2026-12-13"))
    assert dirs["sbn"] == Path("/data/sbn/2026-12-13") and dirs["dnb"] == Path("/data")
    assert data_dirs(Path("/data"))["sbn"] == Path("/data/sbn")


def test_every_step_leaves_fresh_statistics(rebuild_url, fixture_store, tmp_path):
    # a step that rewrites a column (B1: link_status) leaves the planner with stale statistics,
    # and the next step's queries get bad plans (S1: one name-link query took 67 min)
    sample, works = _inputs(tmp_path)
    build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works)
    with connect_build("live", rebuild_url) as conn:
        conn.execute("select pg_stat_force_next_flush()")
        stale = conn.execute("select relname from pg_stat_user_tables where schemaname = 'live'"
                             " and n_mod_since_analyze > 0").fetchall()
    assert stale == []


def test_build_without_a_sample_takes_every_record_of_the_harvests(rebuild_url, fixture_store, tmp_path):
    sample, works = _inputs(tmp_path)
    build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works)
    with connect_build("live", rebuild_url) as conn:
        sampled = snapshot(conn)
    result = build(rebuild_url, None, 2, fixture_dirs(), fixture_store, works, extract_dir=tmp_path / "all",
                   gnd_persons=write_persons_snapshot(tmp_path / "persons"))
    with connect_build("live", rebuild_url) as conn:
        everything = snapshot(conn)
    assert result["steps"]["A"]["rows"] == result["steps"]["read"]["rows"] > 0
    assert (tmp_path / "all" / "all@2.dnb.jsonl").exists()
    assert compare(sampled, everything).deviations == []


def test_a_full_build_without_a_reference_snapshot_stops_before_any_step(rebuild_url, fixture_store, tmp_path):
    # #322: build 18 ran without the persons snapshot, skipped B2's name match and went live
    from catalogue.gnd_snapshots import SnapshotMissing
    _sample, works = _inputs(tmp_path)
    persons = write_persons_snapshot(tmp_path / "persons")
    for works_file, persons_file in ((works, None), (works, tmp_path / "nowhere.jsonl.gz"),
                                     (tmp_path / "nowhere.jsonl.gz", persons)):
        with pytest.raises(SnapshotMissing):
            build(rebuild_url, None, 7, fixture_dirs(), fixture_store, works_file, extract_dir=tmp_path / "all",
                  gnd_persons=persons_file)
    assert "build_7" not in _schemas(rebuild_url)
    assert not (tmp_path / "all").exists()


def test_the_cli_takes_the_reference_snapshots_from_the_data_folder(monkeypatch, tmp_path):
    from rebuild.cli import main
    seen = {}
    monkeypatch.setattr(build_module, "build", lambda *a, **k: seen.update(works=a[5], persons=k["gnd_persons"]) or
                        {"steps": {}, "swap_s": None})
    monkeypatch.setattr(build_module, "save_result", lambda *a: None)
    monkeypatch.setattr(build_module, "rebuild_url", lambda: "postgresql://unused")
    main(["build", "--all", "--build", "9", "--data", str(tmp_path), "--store", str(tmp_path / "store")])
    assert seen == {"works": tmp_path / "works" / "gnd-musical-works.jsonl.gz",
                    "persons": tmp_path / "persons" / "gnd-music-persons.jsonl.gz"}
    sample = tmp_path / "s.txt"
    main(["build", "--sample", str(sample), "--build", "9", "--data", str(tmp_path), "--store", str(tmp_path)])
    assert seen["persons"] is None   # a sample without the snapshot skips the name match


def test_build_creates_a_missing_rebuild_database(rebuild_url, fixture_store, tmp_path):
    import psycopg
    from urllib.parse import urlparse, urlunparse
    parts = urlparse(rebuild_url)
    fresh = urlunparse(parts._replace(path="/eerc_rebuild_fresh_test"))
    admin = urlunparse(parts._replace(path="/postgres"))
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute("drop database if exists eerc_rebuild_fresh_test with (force)")
    sample, works = _inputs(tmp_path)
    try:
        build(fresh, sample, 1, fixture_dirs(), fixture_store, works)
        with connect_build("core", fresh) as conn:
            assert done_steps(conn, f"{sample.stem}@1") == set(STEPS)
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute("drop database if exists eerc_rebuild_fresh_test with (force)")


def _schemas(url: str) -> set[str]:
    with connect_build("public", url) as conn:
        return {r["nspname"] for r in conn.execute("select nspname from pg_namespace")}


def test_a_build_stopped_early_goes_live_only_after_its_last_step(rebuild_url, fixture_store, tmp_path):
    sample, works = _inputs(tmp_path)
    first = build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works, until="B1")
    assert set(first["steps"]) == {"read", "A", "A2", "B1"} and first["swap_s"] is None
    assert "live" not in _schemas(rebuild_url)
    for path in tmp_path.glob("fixtures@1.*.jsonl"):   # a new container: the extract files are gone
        path.unlink()
    rest = build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works, resume=True)
    assert set(rest["steps"]) == set(STEPS[STEPS.index("B2"):]) and rest["swap_s"] is not None
    assert "live" in _schemas(rebuild_url)


def test_a_resumed_build_reads_the_harvests_again_when_its_extract_files_are_gone(rebuild_url, fixture_store,
                                                                                 tmp_path):
    sample, works = _inputs(tmp_path)
    build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works, until="read")
    for path in tmp_path.glob("fixtures@1.*.jsonl"):
        path.unlink()
    result = build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works, resume=True, until="A")
    assert set(result["steps"]) == {"read", "A"}
    assert result["steps"]["A"]["rows"] == result["steps"]["read"]["rows"] > 0


def test_until_must_name_a_step(rebuild_url, fixture_store, tmp_path):
    sample, works = _inputs(tmp_path)
    with pytest.raises(ValueError):
        build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works, until="B9")
    with pytest.raises(ValueError):
        build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works, until="prerender")


def test_the_build_ends_with_figures():
    assert STEPS[-1] == "figures" and "prerender" not in STEPS


def test_the_cli_rejects_until_prerender():
    with pytest.raises(SystemExit):
        jobs._parser().parse_args(["rebuild", "--build", "2", "--harvest", "2026-11-30", "--until", "prerender"])


def test_the_credit_links_run_between_b2_and_b4():
    # B2b before B3: the works read the title person links (#380)
    assert STEPS[STEPS.index("B2"):STEPS.index("B4") + 1] == ("B2", "B2b", "B3", "B3b", "B3c", "B4")


def test_copies_are_read_after_the_discs():
    # B5b to B5d: no disc, recording or other link can rest on what a copy says (#381)
    assert STEPS[STEPS.index("B4"):STEPS.index("B6") + 1] == ("B4", "B5", "B5b", "B5c", "B5d", "B6")

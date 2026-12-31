# lab-works (#381): the build's rule for one work per recording and disc side on exported files gives the
# build's moves.

import csv
import json

import pytest

from rebuild.db import connect_build
from rebuild.lab.discs import run_discs
from rebuild.lab.export import export_lab
from rebuild.lab.files import LabFilesError, open_export
from rebuild.lab.works import run_works, write_report
from tests.rebuild_helpers import build_with_copies


@pytest.fixture
def built(rebuild_url, fixture_store, tmp_path):
    """The moves of the build, and its export with a run of lab-discs."""
    schema = build_with_copies(rebuild_url, fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        moves = {tuple(r.values()) for r in conn.execute(
            "select mention_id, work_id, method from mention_work where method in"
            " ('recording', 'recording_weak', 'disc_side', 'disc_side_weak')")}
    with open_export(export_lab(rebuild_url, tmp_path, schema=schema)) as export:
        run_discs(export, tmp_path / "discs")
        yield moves, export


def _moves(export, run):
    return {tuple(r.values()) for r in export.rows(
        f"select mention_id, to_work, method from read_parquet('{run / 'moves.parquet'}')")}


def test_lab_equals_build(built, tmp_path):
    build, export = built
    assert {method for *_, method in build} >= {"recording", "disc_side"}
    out = run_works(export, tmp_path / "run", tmp_path / "discs")
    assert _moves(export, out) == build
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert run["command"] == "lab-works" and run["counts"]["moves"] == len(build)
    assert f"Same move in build 1: {len(build)} of {len(build)}; only in the lab: 0; only in the build: 0" in \
        write_report(export, out, None, 1).read_text(encoding="utf-8")


def test_without_discs_only_recordings_count(built, tmp_path):
    build, export = built
    out = run_works(export, tmp_path / "run")
    assert _moves(export, out) == {move for move in build if move[2].startswith("recording")}


def test_report_and_review_compare_with_the_old_run(built, tmp_path):
    _, export = built
    old = run_works(export, tmp_path / "old")
    new = run_works(export, tmp_path / "new", tmp_path / "discs")
    report = write_report(export, new, old, 1).read_text(encoding="utf-8")
    with open(new / "review.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    gained = _moves(export, new) - _moves(export, old)
    assert {int(r["mention_id"]) for r in rows} == {mention for mention, *_ in gained}
    [planted] = [r for r in rows if r["external_id"] == "kopie-b"]
    assert (planted["side_how"], planted["to_composer"], planted["evidence_external_id"], planted["credits"]) == (
        "title", "tonsetzer", "kopie-g", "Kopiermann (vocal)")
    assert "| gained | disc_side | title |" in report


def test_a_run_of_another_command_is_refused(built, tmp_path):
    _, export = built
    with pytest.raises(LabFilesError, match="lab-works"):
        run_works(export, tmp_path / "run", run_works(export, tmp_path / "works"))

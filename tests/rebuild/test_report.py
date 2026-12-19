import csv

import pytest

from catalogue.labels import default_registry
from rebuild.compare import Deviation
from rebuild.report import extrapolate, gate_rows, read_classes, split_deviations
from rebuild.samples import block_key


def step(name, sample, rows, seconds):
    return {"step": name, "sample": sample, "rows": rows, "seconds": seconds}


def test_extrapolation_is_linear_for_stage_a_and_fits_growth_on_records_for_stage_b():
    estimates, skipped = extrapolate(
        [step("A", "s1", rows=100, seconds=10), step("A", "s2-05", rows=100, seconds=10),
         step("A", "s2-10", rows=200, seconds=20), step("B3", "s2-05", rows=7, seconds=10),
         step("B3", "s2-10", rows=9, seconds=40)], full_counts={"records": 1000})
    assert estimates["A"]["local_s"] == pytest.approx(100)
    assert estimates["B3"]["k"] == pytest.approx(2.0) and estimates["B3"]["local_s"] == pytest.approx(1000)
    assert estimates["B3"]["staging_s"] == (pytest.approx(2000), pytest.approx(5000))
    assert skipped == []


def test_reading_the_harvests_is_a_fixed_cost_and_missing_fits_are_listed():
    estimates, skipped = extrapolate(
        [step("read", "s1", rows=100, seconds=30), step("A", "s2-05", rows=100, seconds=10),
         step("A", "s2-10", rows=200, seconds=20), step("B4", "s2-05", rows=0, seconds=0),
         step("B4", "s2-10", rows=0, seconds=0)], full_counts={"records": 1000})
    assert estimates["read"]["local_s"] == pytest.approx(30) and estimates["read"]["k"] == 0
    assert "B4" in skipped and "A" in skipped        # A needs S1


def test_unclassified_deviations_are_reported_as_unexplained(tmp_path):
    path = tmp_path / "deviations.csv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["kind", "member_key", "class", "reason"])
        w.writerow(["person", "dnb:1#0/0", "chain", "Wikidata merge order"])
    devs = [Deviation("person", "dnb:1#0/0", ("1",), ("2",)), Deviation("works", "dnb:2#0", ("3",), ("<absent>",))]
    by_class = split_deviations(devs, read_classes(path))
    assert [d.member_key for d in by_class["chain"]] == ["dnb:1#0/0"]
    assert [d.member_key for d in by_class["unexplained"]] == ["dnb:2#0"]


def test_unknown_class_in_the_file_is_refused(tmp_path):
    path = tmp_path / "deviations.csv"
    path.write_text("kind,member_key,class,reason\nperson,x,maybe,?\n", encoding="utf-8")
    with pytest.raises(ValueError):
        read_classes(path)


def test_gate_rows_keep_only_rows_of_sampled_blocks(tmp_path):
    with open(tmp_path / "rows.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["table", "row", "label", "state"])
        w.writeheader()
        w.writerow({"table": "2", "row": "1", "label": "Gramophone", "state": "found"})
        w.writerow({"table": "12", "row": "1", "label": "Pathé", "state": "missed"})
    registry = default_registry()
    m = registry.resolve("Gramophone")
    rows = gate_rows(tmp_path, {block_key(m.family, m.label_id, "Gramophone")}, registry)
    assert [(r["table"], r["row"]) for r in rows] == [("2", "1")]


def test_baseline_is_frozen_once(rebuild_url, today_url, today_snapshot, tmp_path):
    from rebuild.baseline import freeze
    from rebuild.db import connect_build
    from rebuild.samples import write_sample
    from rebuild.snapshot import load_snapshot
    one = next(iter(today_snapshot.groups["disc"]))
    write_sample(tmp_path / "s9.txt", {one})
    assert freeze(today_url, rebuild_url, [tmp_path / "s9.txt"]) == {"s9": 1}
    with connect_build("core", rebuild_url) as conn:
        assert set(load_snapshot(conn, "baseline:s9").groups["disc"]) == {one}
    with pytest.raises(SystemExit):
        freeze(today_url, rebuild_url, [tmp_path / "s9.txt"])


def test_a_build_saves_its_results_and_snapshot_for_the_report(rebuild_url, fixture_store, tmp_path):
    from rebuild.build import build, save_result
    from rebuild.db import connect_build
    from rebuild.report import write_report
    from rebuild.snapshot import load_snapshot
    from tests.rebuild.test_build import _inputs
    from tests.rebuild.today import fixture_dirs
    sample, works = _inputs(tmp_path)
    result = build(rebuild_url, sample, 1, fixture_dirs(), fixture_store, works)
    path = save_result(rebuild_url, sample, 1, result, tmp_path / "results")
    with connect_build("core", rebuild_url) as conn:
        built = load_snapshot(conn, "build:fixtures")
    assert path.exists() and built.groups["disc"]
    loaded = []

    def pairs():        # one sample at a time: the snapshots of all samples do not fit in memory together
        for name in ("a", "b"):
            loaded.append(name)
            yield name, built, built

    text = write_report(tmp_path / "report.md", {"fixtures@1": result}, pairs(), {}, {"records": 100}, {})
    assert "## Quality: a" in text and "## Quality: b" in text and "**unexplained: 0**" in text
    assert loaded == ["a", "b"]


def test_a_reference_separates_rebuild_deviations_from_sample_effects(tmp_path):
    from rebuild.report import write_report
    from rebuild.snapshot import Snapshot

    def snap(disc):
        return Snapshot(groups={"disc": disc}, methods={"disc": {}}, anchors={"disc": {}})

    today = snap({"dnb:1": frozenset({1}), "dnb:2": frozenset({1})})       # joined through a record outside
    built = snap({"dnb:1": frozenset({7}), "dnb:2": frozenset({8})})
    reference = snap({"dnb:1": frozenset({3}), "dnb:2": frozenset({4})})   # today's jobs on the sample
    text = write_report(tmp_path / "r.md", {}, [("s2-05", today, built, reference)], {}, {"records": 1}, {})
    assert "### Against today's jobs on the same sample" in text
    assert "| s2-05 | 0 | 2 |" in text                    # rebuild deviations, sample and history effects
    assert "| disc | 2 | 1.0000 |" in text

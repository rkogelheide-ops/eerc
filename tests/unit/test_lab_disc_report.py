# The report of lab-discs (#366) on a small export written by the test. No database.

import csv

import pytest

from catalogue import disc_copies
from catalogue.disc_copies import Unit
from rebuild.lab.disc_report import changes, neighbours, write_report
from rebuild.lab.discs import matrix_state, run_discs
from rebuild.lab.files import LabFilesError
from tests.unit.test_lab_report import write_export

SOURCES = {1: "dnb", 2: "dnb", 3: "discogs", 4: "bnf", 5: "discogs", 6: "bnf"}
# 1 + 2 are the sides of one disc, 3 its copy; 4 and 5 share one side of two; 6 has no matrix.
MENTIONS = [(1, 11), (2, 12), (3, 11), (3, 12), (4, 13), (4, 14), (5, 13), (5, 15), (6, None), (6, None)]
NUMBERS = {1: "|100|", 2: "|100|", 3: "|100|", 4: "|200|", 5: "|200|", 6: "|100|"}


def export_of(folder, numbers=NUMBERS, mentions=MENTIONS, titles=True):
    """titles=False: nothing but the matrices can join two units."""
    return write_export(
        folder,
        record=[{"record_id": r, "source": s, "external_id": f"e{r}", "disc_id": 1 if r < 4 else r,
                 "own_disc_id": r} for r, s in SOURCES.items()],
        mention=[{"mention_id": i, "record_id": r, "merged_recording_id": rec, "title": f"Title {rec}" if titles else None,
                  "matrix_raw": rec and f"M {rec}"} for i, (r, rec) in enumerate(mentions)],
        recording=[{"recording_id": rec, "matrix_key": f"f|M|{rec}|"} for rec in range(11, 17)],
        issue=[{"record_id": r, "kind": "disc", "family": "f", "catalog_body": body, "uncertain": False,
                "label_raw": "F", "catalog_raw": body.strip("|")} for r, body in numbers.items()],
        dnb_link=[{"record_id": 1, "target_external_id": "e2"}])


def report_of(export, out, old=None):
    merged = run_discs(export, out)
    return write_report(export, out, old, 366, merged).read_text(encoding="utf-8")


def join_all(a, b):
    """A rule that ignores the sides."""
    return "join"


def test_changes():
    old, new = {1: 1, 2: 2, 3: 3, 4: 3}, {1: 1, 2: 1, 3: 3, 4: 4}
    found = changes(old, new, {(3, 4)}, {(1, 2)})
    assert found.joined == [(1, 2)] and found.separated == [(3, 4)]


def test_unchanged_pairs_are_no_change():
    same = {1: 1, 2: 1}
    found = changes(same, same, {(1, 2)}, {(1, 2)})
    assert found.joined == [] and found.separated == []


def test_neighbours_are_three_apart():
    units = [Unit((i,), frozenset({k}), ()) for i, k in enumerate(["f#DA|1488|", "f#DA|1491|", "f#DB|1491|", "f#DA|1489|"])]
    sources = [frozenset({"dnb"}), frozenset({"bnf"}), frozenset({"bnf"}), frozenset({"bnf"})]
    assert list(neighbours(units, sources)) == [(0, 1)]


def test_neighbours_skip_same_source_low_numbers_and_common_keys():
    dnb, bnf = frozenset({"dnb"}), frozenset({"bnf"})
    def found(keys_a, keys_b, sources):
        return list(neighbours([Unit((1,), frozenset(keys_a), ()), Unit((2,), frozenset(keys_b), ())], sources))
    assert found({"f#|500|"}, {"f#|503|"}, [dnb, bnf]) == [(0, 1)]
    assert found({"f#|500|"}, {"f#|503|"}, [dnb, dnb]) == []
    assert found({"f#|50|"}, {"f#|53|"}, [dnb, bnf]) == []
    assert found({"f#|500|", "g#|1|"}, {"f#|503|", "g#|1|"}, [dnb, bnf]) == []


def test_without_old_run_the_build_is_the_measure(tmp_path):
    with export_of(tmp_path / "export", titles=False) as export:
        text = report_of(export, tmp_path / "run")
    assert "4 of 4 discs hold the same records as in build 1." in text
    assert "joined: 0" in text and "separated: 0" in text
    assert "| - | one_side | 1 | 0 |" in text and "| - | not_comparable | 2 | 0 |" in text
    assert "This rule joins nothing without matrices" in text


def test_a_changed_rule_shows(tmp_path, monkeypatch):
    with export_of(tmp_path / "export") as export:
        report_of(export, tmp_path / "old")
        monkeypatch.setattr(disc_copies, "_compare_classes", join_all)
        text = report_of(export, tmp_path / "new", tmp_path / "old")
        with open(tmp_path / "new" / "review.csv", encoding="utf-8", newline="") as f:
            review = {(r["a_external_id"], r["b_external_id"]): r for r in csv.DictReader(f)}
        back = report_of(export, tmp_path / "same", tmp_path / "new")
    assert "2 of 4 discs" not in text and "discs | 4 | 2 |" in text
    assert "joined: 3" in text and "separated: 0" in text            # 1-6, 3-6 and 4-5
    assert "| one_side | join | 1 | 1 |" in text and "| titles_fit_both_ways | join | 2 | 2 |" in text
    assert set(review) == {("e1 ; e2", "e6"), ("e3", "e6"), ("e4", "e5")}
    assert review["e4", "e5"]["old_verdict"] == "one_side"
    assert review["e4", "e5"]["a_titles"] == "Title 13 ; Title 14" and review["e4", "e5"]["a_matrices"] == "M 13 ; M 14"
    assert "This rule joins nothing without matrices" not in text
    assert "joined: 0" in back                                       # the rule is still patched


def test_separated_pairs_are_listed(tmp_path, monkeypatch):
    with export_of(tmp_path / "export") as export:
        with monkeypatch.context() as patched:
            patched.setattr(disc_copies, "_compare_classes", join_all)
            report_of(export, tmp_path / "old")
        text = report_of(export, tmp_path / "new", tmp_path / "old")
    assert "separated: 3" in text and "e4" in text.split("## Verdicts")[0]


def test_contradictions_are_counted(tmp_path, monkeypatch):
    """A pair the matrices keep apart ends up on one disc through a third unit."""
    from rebuild.lab import disc_report
    with export_of(tmp_path / "export") as export:
        run = tmp_path / "run"
        merged = run_discs(export, run)
        export.db.execute(f"copy (select record_id, case when record_id = 5 then 4 else disc_id end disc_id"
                          f" from read_parquet('{run / 'discs.parquet'}')) to '{run / 'new.parquet'}' (format parquet)")
        (run / "new.parquet").replace(run / "discs.parquet")
        text = disc_report.write_report(export, run, None, 366, merged).read_text(encoding="utf-8")
    assert "Contradictions: 0 -> 1" in text


def test_pair_in_one_run_only(tmp_path):
    with export_of(tmp_path / "export") as export:
        report_of(export, tmp_path / "old")
        export.db.execute(f"copy (from read_parquet('{tmp_path / 'old' / 'pairs.parquet'}') where verdict <> 'join')"
                          f" to '{tmp_path / 'p.parquet'}' (format parquet)")
        (tmp_path / "p.parquet").replace(tmp_path / "old" / "pairs.parquet")
        text = report_of(export, tmp_path / "new", tmp_path / "old")
    assert "| - | join | 1 | 1 |" in text


def test_too_large_keys_are_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(disc_copies, "MAX_KEY_UNITS", 2)
    with export_of(tmp_path / "export") as export:
        text = report_of(export, tmp_path / "run")
    assert "| new | key_too_large | 1 | 3 |" in text


def test_export_without_disc_data_is_refused(tmp_path):
    with export_of(tmp_path / "export") as export:
        del export.manifest["tables"]["issue"]
        with pytest.raises(LabFilesError, match="lab-export"):
            run_discs(export, tmp_path / "run")


def test_matrix_state():
    a, b, c, d = (frozenset({("r", i)}) for i in range(4))
    none = frozenset()
    assert matrix_state([a, b], [b, a]) == "same"
    assert matrix_state([a, b], [c, d]) == "different"
    assert matrix_state([a, b], [a, c]) == "one_side"
    assert matrix_state([a, b], [a, b, c]) == "side_count"
    assert matrix_state([a, none], [a, b]) == "partly_same"
    assert matrix_state([a, none], [b, none]) == "partly_different"
    assert matrix_state([a], [b, c]) == "partly_different"
    assert matrix_state([none, none], [a, b]) == "unknown"


def _control(text, name):
    return next(line for line in text.splitlines() if line.startswith(f"| {name} |")).split(" | ")[2:4]


@pytest.mark.parametrize("result", ["join", "title"])
def test_the_measure_does_not_depend_on_the_rule(tmp_path, monkeypatch, result):
    """A rule that joins what the matrices keep apart must show up, whatever it calls the join."""
    differing = [(5, 16) if m == (5, 13) else m for m in MENTIONS]
    with export_of(tmp_path / "export", mentions=differing, titles=False) as export:
        before = report_of(export, tmp_path / "old")
        monkeypatch.setattr(disc_copies, "JOINS", frozenset({"join", "title"}))
        monkeypatch.setattr("rebuild.lab.disc_report.JOINS", frozenset({"join", "title"}))
        monkeypatch.setattr(disc_copies, "_compare_classes", lambda a, b: result)
        after = report_of(export, tmp_path / "new", tmp_path / "old")
    assert "Contradictions: 0 -> 1" in after
    assert _control(before, "Matrices agree") == ["1", "0"] and _control(after, "Matrices agree") == ["1", "1"]
    assert _control(before, "Matrices differ") == ["1", "0"] and _control(after, "Matrices differ") == ["1", "1"]

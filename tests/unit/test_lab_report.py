# The report of lab-persons (#366) on small exports written by the test. No database.

import csv
import inspect
import json

import pytest

from rebuild.lab.export import TABLES, TEXT
from rebuild.lab.files import LabFilesError, duckdb_session, open_export, quoted
from rebuild.lab.persons import export_id, run_persons
from rebuild.lab.report import compare, hide_given_name, name_kind, open_run, sample_effect, write_report


def write_export(folder, build=1, **rows):
    """A finished export with these rows per table (dicts; missing columns are null)."""
    folder.mkdir(parents=True)
    db = duckdb_session(folder / "tmp")
    tables = {}
    for table in TABLES:
        columns = ", ".join(f"{c} {'VARCHAR' if kind == TEXT else kind}" for c, (_, kind) in table.columns.items())
        db.execute(f"create table {table.name} ({columns})")
        for row in rows.get(table.name, []):
            db.execute(f"insert into {table.name} values ({', '.join('?' * len(table.columns))})",
                       [row.get(c) for c in table.columns])
        db.execute(f"copy {table.name} to {quoted(folder / f'{table.name}.parquet')} (format parquet)")
        tables[table.name] = {"rows": len(rows.get(table.name, [])), "columns": list(table.columns)}
    db.close()
    (folder / "manifest.json").write_text(json.dumps({"format": 1, "scope": "all", "build": build, "tables": tables}))
    return open_export(folder)


def credit(mention, name, category, person=None, method=None, position=1, **more):
    return {"mention_id": mention, "position": position, "name": name, "category": category, "person_id": person,
            "method": method, "no_role": category in ("author", "composer"), "no_hint": method != "authority",
            "source_text": name, **more}


# Persons: 1 is known by "Jean Gilbert", 2 only by the surname Holm; 3 and 4 share the name Kurt Weil.
PERSONS = [
    {"person_id": 1, "name": "Gilbert, Jean", "gnd": "g1", "kind": "person"},
    {"person_id": 2, "name": "Holm, Greta", "gnd": "g2", "kind": "person"},
    {"person_id": 3, "name": "Weil, Kurt", "gnd": "g3", "kind": "person"},
    {"person_id": 4, "name": "Weil, Kurt", "discogs": "d4", "kind": "person"},
]
KNOWN = [credit(m, "Jean Gilbert", "composer", 1, "authority") for m in (1, 2, 3)] + [
    credit(4, "Greta Holm", "vocal", 2, "authority")]


def small_export(folder, credits, build=1):
    mentions = sorted({c["mention_id"] for c in [*KNOWN, *credits]})
    return write_export(
        folder, build, person=PERSONS, credit=[*KNOWN, *credits],
        mention=[{"mention_id": m, "record_id": m, "title": f"Title {m}", "own_ok": False} for m in mentions],
        record=[{"record_id": m, "source": "dnb", "holding": True, "external_id": f"x{m}"} for m in mentions])


CREDITS = [
    credit(10, "Jean Gilbert", "author"),                          # open -> 1: gained, full name
    credit(11, "Gilbert", "author"),                               # open -> 1: gained, surname
    credit(12, "Greta Holm", "vocal", 2, "unique_name"),           # equal
    credit(13, "Kurt Weil", "author", 3, "unique_name"),           # -> open: lost
    credit(14, "Greta Holm", "vocal", 1, "unique_name"),           # -> 2: other person
    credit(15, "Greta Holm", "vocal", 2, "dominant_name"),         # same person, other rule
]


def report(export, tmp_path, name="run", **options):
    out = run_persons(export, tmp_path / name)
    options = {"old": None, "verdicts": None, "groups": (), "seed": 366, **options}
    return write_report(export, out, **options).read_text(encoding="utf-8"), out


def review(out):
    with open(out / "review.csv", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_name_kind():
    assert [name_kind(n) for n in ("Jean Gilbert", "J. Gilbert", "Herm. Abendroth", "Gilbert")] == \
        ["full", "initial", "initial", "surname"]
    assert name_kind("Orchestra with Crosby") == "not_linkable"


def test_compare():
    cases = {((None, None), (None, None)): "open", ((None, None), (1, "unique_name")): "gained",
             ((1, "unique_name"), (None, None)): "lost", ((1, "unique_name"), (2, "unique_name")): "other_person",
             ((1, "unique_name"), (1, "dominant_name")): "other_rule", ((1, "unique_name"), (1, "unique_name")): "equal"}
    assert {k: compare(*k) for k in cases} == cases


def test_hide_given_name():
    assert hide_given_name("Gilbert, Jean") == hide_given_name("Jean Gilbert") == "Gilbert"
    assert hide_given_name("Willy Weber (3)") == "Weber"
    assert hide_given_name("(Dir.) Johann Strauss jr.") == "Strauss"


def test_gain_loss_table(tmp_path):
    with small_export(tmp_path / "build-1", CREDITS) as export:
        text, out = report(export, tmp_path)
    assert "compared with the links of build 1" in text
    assert "| gained | 2 |" in text and "| lost | 1 |" in text and "| other person | 1 |" in text
    assert "| same person, other rule | 1 |" in text and "| unchanged | 1 |" in text
    assert "| dnb | author | full | 1 | 1 | 0 | 0 |" in text          # gained 10, lost 13
    assert "| dnb | author | surname | 1 | 0 | 0 | 0 |" in text
    assert "| dnb | vocal | full | 0 | 0 | 1 | 1 |" in text
    assert "Open DNB author credits: 2 -> 1" in text
    assert {r["mention_id"]: r["person_id"] for r in review(out)} == {"10": "1", "11": "1", "14": "2"}
    row = next(r for r in review(out) if r["mention_id"] == "14")
    assert (row["external_id"], row["title"], row["old_person_id"], row["person_name"]) == \
        ("x14", "Title 14", "1", "Holm, Greta")


def test_a_run_compared_with_itself_has_no_differences(tmp_path):
    with small_export(tmp_path / "build-1", CREDITS) as export:
        old = run_persons(export, tmp_path / "old")
        text, out = report(export, tmp_path, old=old)
    assert "compared with the run" in text
    assert "| gained | 0 |" in text and "| lost | 0 |" in text and review(out) == []


def test_uncommitted_code_is_named(tmp_path):
    with small_export(tmp_path / "build-1", CREDITS) as export:
        old = run_persons(export, tmp_path / "old")
        data = json.loads((old / "run.json").read_text())
        (old / "run.json").write_text(json.dumps({**data, "commit": "0123456789abcdef+changes"}))
        text, _ = report(export, tmp_path, old=old)
    assert "code 012345678 with uncommitted changes" in text


def test_old_run_of_another_export_is_refused(tmp_path):
    with small_export(tmp_path / "build-2", CREDITS, build=2) as other:
        old = run_persons(other, tmp_path / "old")
    with small_export(tmp_path / "build-1", CREDITS) as export:
        with pytest.raises(LabFilesError, match="another export"):
            report(export, tmp_path, old=old)
        (old / "run.json").unlink()
        with pytest.raises(LabFilesError, match="run.json"):
            report(export, tmp_path, old=old)


def test_controls(tmp_path):
    more = [credit(20, "Jean Gilbert", "composer", 1, "unique_name"),        # hidden: "Gilbert" -> 1, right
            credit(21, "Greta Holm", "vocal", 2, "unique_name"),             # hidden: a surname never links a singer
            credit(22, "Jean Gilbert", "composer", 1, "recording_context"),  # by the side: right without it
            credit(23, "Kurt Weil", "composer", 3, "work_composer")]         # by the side: stays open without it
    with small_export(tmp_path / "build-1", more) as export:
        text, _ = report(export, tmp_path)
    side, hidden = text.split("### By the side")[1].split("### Full name hidden")
    assert "| all | full | 2 | 1 | 1 | 100.0 % |" in side
    assert "| all | full | 2 | 1 | 1 | 100.0 % |" in hidden.split("## ")[0]


def test_control_without_likeness_is_marked(tmp_path):
    with small_export(tmp_path / "build-1", [credit(20, "Jean Gilbert", "composer", 1, "unique_name"),
                                             credit(11, "Gilbert", "author")]) as export:
        text, _ = report(export, tmp_path)
    marked = [line for line in text.splitlines() if "says little" in line]
    assert len(marked) >= 1 and all("surname" in line for line in marked)


def test_empty_groups_print_no_cases(tmp_path):
    with small_export(tmp_path / "build-1", []) as export:
        text, out = report(export, tmp_path)
    assert text.count("no cases") >= 3 and review(out) == []


def test_review_is_stable_and_limited(tmp_path):
    many = [credit(100 + n, "Gilbert" if n % 2 else "Jean Gilbert", "author") for n in range(300)]
    with small_export(tmp_path / "build-1", many) as export:
        _, first = report(export, tmp_path, "a")
        _, second = report(export, tmp_path, "b")
        _, surnames = report(export, tmp_path, "c", groups=("surname",))
        _, other_seed = report(export, tmp_path, "d", seed=1)
    assert len(review(first)) == 100 and review(first) == review(second) != review(other_seed)
    assert len(review(surnames)) == 100 and {r["name_kind"] for r in review(surnames)} == {"surname"}


def test_sample_effect():
    items = {"person|dnb|x1|Wagner|Wagner|-": {"verdict": "should", "target": 15},
             "person|dnb|x2|a | b, Tenor|b|7#2": {"verdict": "right"},
             "person|dnb|x3|Kapelle|Kapelle|-": {"verdict": "missing"},
             "person|dnb|x4|Bach|Bach|-": {"verdict": "should", "target": "new person"},
             "person|dnb|x5|Haydn|Haydn|-": {"verdict": "should", "target": 16},
             "work|dnb|x1|T|-": {"verdict": "should", "target": 3}}
    old = {("dnb", "x2", "a | b, Tenor", "b"): {7}}
    new = {("dnb", "x1", "Wagner", "Wagner"): {15}, ("dnb", "x2", "a | b, Tenor", "b"): {8},
           ("dnb", "x3", "Kapelle", "Kapelle"): {9}, ("dnb", "x4", "Bach", "Bach"): {10},
           ("dnb", "x5", "Haydn", "Haydn"): {17}}
    effect = sample_effect({"recordings": {"1": {"items": items}}}, old, new)
    assert effect.now_right == ["person|dnb|x1|Wagner|Wagner|-"]
    assert effect.lost_right == ["person|dnb|x2|a | b, Tenor|b|7#2"]
    assert effect.to_check == ["person|dnb|x3|Kapelle|Kapelle|-", "person|dnb|x4|Bach|Bach|-",
                               "person|dnb|x5|Haydn|Haydn|-"]


def test_sample_effect_of_a_link_already_right():
    """A `should` that an earlier build fulfilled is a right link: losing it or changing it counts as lost."""
    keys = [f"person|dnb|x{i}|Wagner|Wagner|-" for i in range(1, 6)]
    items = {key: {"verdict": "should", "target": 15} for key in keys}
    credits = [("dnb", f"x{i}", "Wagner", "Wagner") for i in range(1, 5)]     # x5 is not in the lab's scope
    old = dict(zip(credits, ({15}, {15}, {15}, set())))
    new = dict(zip(credits, ({15}, set(), {8}, set())))
    effect = sample_effect({"recordings": {"1": {"items": items}}}, old, new)
    assert effect.lost_right == keys[1:3]
    assert not effect.now_right and not effect.to_check
    assert (effect.judged, effect.in_scope, effect.missed_before, effect.missed_after) == (5, 4, 1, 3)


def test_sample_effect_of_a_link_where_none_is_right():
    key = "person|dnb|x1|Kapelle|Kapelle|-"
    credit = ("dnb", "x1", "Kapelle", "Kapelle")
    verdicts = {"recordings": {"1": {"items": {key: {"verdict": "right"}}}}}
    assert sample_effect(verdicts, {credit: set()}, {credit: {9}}).to_check == [key]


def test_report_shows_the_sample_effect(tmp_path):
    verdicts = tmp_path / "verdicts.json"
    verdicts.write_text(json.dumps({"recordings": {"1": {"items": {
        "person|dnb|x11|Gilbert|Gilbert|-": {"verdict": "should", "target": 1},
        "person|dnb|gone|Gilbert|Gilbert|-": {"verdict": "should", "target": 1}}}}}))
    with small_export(tmp_path / "build-1", CREDITS) as export:
        text, _ = report(export, tmp_path, verdicts=verdicts)
    assert "1 of 2 judged credits are in scope" in text and "missed persons: 1 -> 0" in text
    assert "missed persons now right: 1" in text and "person|dnb|x11|Gilbert|Gilbert|-" in text


def test_index_is_built_again_when_the_code_that_feeds_it_changes(tmp_path, monkeypatch):
    from rebuild.lab import persons
    build = persons._build_knowledge

    def other(export):
        return build(export)._replace(evidence="other")

    with small_export(tmp_path / "build-1", CREDITS) as export:
        assert persons.load_knowledge(export).evidence != "other"
        monkeypatch.setattr(persons, "_build_knowledge", other)
        assert persons.load_knowledge(export).evidence == "other"


def test_index_key_covers_the_stored_class():
    from rebuild.lab import persons
    assert inspect.getsource(persons.Knowledge) in persons.index_sources()


def test_run_of_another_command_is_refused(tmp_path):
    with write_export(tmp_path / "export") as export:
        (tmp_path / "run.json").write_text(json.dumps({"export": export_id(export), "build": 1}))
        assert open_run(tmp_path, export)["build"] == 1
        with pytest.raises(LabFilesError, match="lab-persons, not of lab-discs"):
            open_run(tmp_path, export, "lab-discs")

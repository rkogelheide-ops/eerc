# SBN harvest: label x year queries, paging, filter, de-duplication, resume, gaps.
# The Z39.50 side is a fake Runner; records are synthetic raw dicts.

import json

import pytest

from catalogue.harvest.sbn import (HarvestGap, harvest, label_query, report_labels, rest_query,
                                   year_query)

YEARS = range(1930, 1932)


def rec(n, *, scope=True, lvl="1", label="Odeon", parent=None):
    df = [["126", " ", " ", [["a", "ad||" if scope else "ab||"]]], ["210", " ", " ", [["c", label]]]]
    if parent:
        df.append(["463", " ", "1", [["1", f"001IT\\ICCU\\DDS\\{parent}"]]])
    return {"leader": "00000njm" + lvl + " 2200000   4500", "cf": {"001": f"IT\\ICCU\\DDS\\{n:07d}"}, "df": df}


class FakeRunner:
    def __init__(self, by_query, empty_at=None):
        self.by_query, self.empty_at = by_query, dict(empty_at or {})
        self.fetches = []

    def hits(self, query):
        if query not in self.by_query and query.startswith("@attr 1=1018"):
            # A label's total: everything under its year and rest queries.
            return sum(len(v) for q, v in self.by_query.items() if q != query and query in q)
        return len(self.by_query.get(query, []))

    def fetch(self, query, start, count):
        self.fetches.append((query, start))
        key = (query, start)
        if self.empty_at.get(key, 0) > 0:
            self.empty_at[key] -= 1
            return []
        return self.by_query.get(query, [])[start - 1:start - 1 + count]


def run(runner, tmp_path, labels=("Odeon",), **kw):
    kw.setdefault("direct_limit", 0)          # these tests exercise the label x year path
    return harvest(runner, tmp_path, list(labels), YEARS, pause=0, sleep=lambda s: None, **kw)


def lines(tmp_path):
    return [json.loads(l) for l in (tmp_path / "sbn_records.jsonl").read_text(encoding="utf-8").splitlines()]


def test_pages_each_year_and_the_rest(tmp_path):
    many = [rec(i) for i in range(120)]
    runner = FakeRunner({label_query("Odeon"): many + [rec(500)], year_query("Odeon", 1930): many,
                         rest_query("Odeon"): [rec(500)]})
    report = run(runner, tmp_path)
    assert [s for q, s in runner.fetches if q == year_query("Odeon", 1930)] == [1, 51, 101]
    assert report["Odeon"] == {"total": 121, "years_sum": 120, "rest": 1, "kept": 121}
    assert len(lines(tmp_path)) == 121


def test_keeps_only_in_scope_records(tmp_path):
    runner = FakeRunner({year_query("Odeon", 1930): [rec(1), rec(2, scope=False)]})
    run(runner, tmp_path)
    assert [r["cf"]["001"] for r in lines(tmp_path)] == ["IT\\ICCU\\DDS\\0000001"]


def test_same_disc_under_two_labels_written_once(tmp_path):
    runner = FakeRunner({year_query("Odeon", 1930): [rec(1)], year_query("Grammofono", 1930): [rec(1)]})
    report = run(runner, tmp_path, labels=("Odeon", "Grammofono"))
    assert len(lines(tmp_path)) == 1
    assert report["Grammofono"]["kept"] == 0


def test_empty_page_while_hits_remain_stops(tmp_path):
    q = year_query("Odeon", 1930)
    runner = FakeRunner({q: [rec(i) for i in range(120)]}, empty_at={(q, 51): 2})
    with pytest.raises(HarvestGap, match=r"Odeon.*1930.*51"):
        run(runner, tmp_path)
    state = json.loads((tmp_path / "sbn_state.json").read_text())
    assert state["current"] == {"query": q, "next": 51}
    assert not (tmp_path / "sbn_done.json").exists()


def test_empty_page_retried_once(tmp_path):
    q = year_query("Odeon", 1930)
    runner = FakeRunner({q: [rec(i) for i in range(120)]}, empty_at={(q, 51): 1})
    run(runner, tmp_path)
    assert len(lines(tmp_path)) == 120


def test_resume_continues_at_saved_page(tmp_path):
    q = year_query("Odeon", 1930)
    records = [rec(i) for i in range(120)]
    runner = FakeRunner({q: records}, empty_at={(q, 51): 2})
    with pytest.raises(HarvestGap):
        run(runner, tmp_path)
    resumed = FakeRunner({q: records})
    run(resumed, tmp_path)
    assert [s for qq, s in resumed.fetches if qq == q] == [51, 101]
    ids = [r["cf"]["001"] for r in lines(tmp_path)]
    assert len(ids) == len(set(ids)) == 120


def test_side_record_without_its_disc_fetches_the_disc(tmp_path):
    side = rec(11, lvl="2", parent="0000010")
    disc = rec(10)
    runner = FakeRunner({year_query("Odeon", 1930): [side], "@attr 1=1032 DDS0000010": [disc]})
    run(runner, tmp_path)
    assert ("@attr 1=1032 DDS0000010", 1) in runner.fetches
    assert [r["cf"]["001"] for r in lines(tmp_path)] == ["IT\\ICCU\\DDS\\0000010"]


def test_side_record_whose_disc_arrived_is_not_refetched(tmp_path):
    runner = FakeRunner({year_query("Odeon", 1930): [rec(10), rec(11, lvl="2", parent="0000010")]})
    run(runner, tmp_path)
    assert not [q for q, _ in runner.fetches if q.startswith("@attr 1=1032")]
    assert len(lines(tmp_path)) == 1


def test_done_marker_written_last_with_report(tmp_path):
    runner = FakeRunner({year_query("Odeon", 1930): [rec(1)]})
    run(runner, tmp_path)
    done = json.loads((tmp_path / "sbn_done.json").read_text())
    assert done["records"] == 1
    assert done["labels"] == ["Odeon"]
    assert done["years"] == [1930, 1931]
    assert done["report"]["Odeon"]["kept"] == 1


def test_limit_stops_after_n_records_without_done_marker(tmp_path):
    runner = FakeRunner({year_query("Odeon", 1930): [rec(i) for i in range(120)]})
    run(runner, tmp_path, limit=60)
    assert 60 <= len(lines(tmp_path)) < 120
    assert not (tmp_path / "sbn_done.json").exists()


def test_report_labels_counts_unsearched_labels(tmp_path):
    runner = FakeRunner({year_query("Odeon", 1930): [rec(1), rec(2, label="Fonodisc"), rec(3, label="Fonodisc"),
                                                     rec(4, label="Cetra")]})
    run(runner, tmp_path)
    assert report_labels(tmp_path, ["odeon"]) == [("Fonodisc", 2), ("Cetra", 1)]
    assert (tmp_path / "sbn_labels_found.tsv").read_text(encoding="utf-8").splitlines()[0] == "Fonodisc\t2"


def test_queries():
    # Phrase search (4=1): as a word search, "M-G-M" found 491,813 records, as a phrase 410.
    assert label_query('La "Voce"') == '@attr 1=1018 @attr 4=1 "La \\"Voce\\""'
    assert year_query("Odeon", 1930) == '@and @attr 1=1018 @attr 4=1 "Odeon" @attr 1=31 1930'
    rest = rest_query("Odeon")
    assert rest.startswith('@not @attr 1=1018 @attr 4=1 "Odeon" @or')
    assert rest.count("@attr 1=31") == 231 and "@attr 1=31 1800" in rest and "@attr 1=31 2030" in rest


def test_small_label_is_paged_directly_without_years(tmp_path):
    records = [rec(i) for i in range(120)]
    runner = FakeRunner({label_query("Odeon"): records})
    report = run(runner, tmp_path, direct_limit=2000)
    assert {q for q, _ in runner.fetches} == {label_query("Odeon")}
    assert report["Odeon"] == {"total": 120, "years_sum": None, "rest": None, "kept": 120}
    assert len(lines(tmp_path)) == 120


def test_big_label_is_split_by_year(tmp_path):
    many = [rec(i) for i in range(30)]
    runner = FakeRunner({label_query("Odeon"): many, year_query("Odeon", 1930): many})
    run(runner, tmp_path, direct_limit=10)
    assert {q for q, _ in runner.fetches} == {year_query("Odeon", 1930)}


def test_report_labels_skips_names_containing_a_searched_label(tmp_path):
    # A phrase search for "Grammofono" also finds "Disco Grammofono"; "disco 3" is set numbering.
    runner = FakeRunner({year_query("Odeon", 1930): [rec(1, label="Disco Grammofono"), rec(2, label="disco 3"),
                                                     rec(3, label="Hit of the Week")]})
    run(runner, tmp_path)
    assert report_labels(tmp_path, ["Odeon", "Grammofono"]) == [("Hit of the Week", 1)]

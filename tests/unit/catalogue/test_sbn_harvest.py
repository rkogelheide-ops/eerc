# SBN harvest: label x year queries, paging, filter, de-duplication, resume, gaps.
# The Z39.50 side is a fake Runner; records are synthetic raw dicts.

import json

import pytest

from catalogue.harvest.sbn import (HarvestGap, fetch_listed, harvest, main, label_query, prefix_query, report_labels, rest_query,
                                   year_query)
from catalogue.harvest.sbn_marc import bid

YEARS = range(1930, 1932)


def rec(n, *, scope=True, lvl="1", label="Odeon", parent=None, pole="DDS", bib="m", link="463"):
    df = [["126", " ", " ", [["a", "ad||" if scope else "ab||"]]], ["210", " ", " ", [["c", label]]]]
    if parent:
        df.append([link, " ", "1", [["1", f"001IT\\ICCU\\DDS\\{parent}"]]])
    return {"leader": "00000nj" + bib + lvl + " 2200000   4500", "cf": {"001": f"IT\\ICCU\\{pole}\\{n:07d}"}, "df": df}


class FakeRunner:
    """by_query: the result set each query has now. counted: an older hit count that hits()
    reports (the result set changed between the count and the paging). empty_at / short_at:
    (query, start) -> how many times that page comes back empty / one record short."""

    def __init__(self, by_query, empty_at=None, short_at=None, counted=None):
        self.by_query, self.empty_at, self.short_at = by_query, dict(empty_at or {}), dict(short_at or {})
        self.counted = dict(counted or {})
        self.fetches = []

    def records(self, query):
        if " @attr 1=1032 @attr 5=1 " in query:
            # A BID prefix search (truncated) inside a result set.
            base, prefix = query.removeprefix("@and ").rsplit(" @attr 1=1032 @attr 5=1 ", 1)
            return [r for r in self.records(base) if bid(r).startswith(prefix)]
        return self.by_query.get(query, [])

    def total(self, query):
        if query not in self.by_query and query.startswith("@attr 1=1018"):
            # A label's total: everything under its year and rest queries.
            return sum(len(v) for q, v in self.by_query.items() if q != query and query in q)
        return len(self.records(query))

    def hits(self, query):
        return self.counted.get(query, self.total(query))

    def fetch(self, query, start, count):
        self.fetches.append((query, start))
        key = (query, start)
        page = self.records(query)[start - 1:start - 1 + count]
        if self.empty_at.get(key, 0) > 0:
            self.empty_at[key] -= 1
            page = []
        elif self.short_at.get(key, 0) > 0:
            self.short_at[key] -= 1
            page = page[:-1]
        return self.total(query), page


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
    side = rec(11, lvl="2", bib="a", parent="0000010")
    disc = rec(10)
    runner = FakeRunner({year_query("Odeon", 1930): [side], "@attr 1=1032 DDS0000010": [disc]})
    run(runner, tmp_path)
    assert ("@attr 1=1032 DDS0000010", 1) in runner.fetches
    assert [r["cf"]["001"] for r in lines(tmp_path)] == ["IT\\ICCU\\DDS\\0000010"]


def test_album_disc_is_kept_and_listed_as_child(tmp_path):
    disc = rec(21, lvl="2", parent="0000020", link="461")
    runner = FakeRunner({year_query("Odeon", 1930): [disc], "@attr 1=1032 DDS0000020": []})
    run(runner, tmp_path)
    assert [bid(r) for r in lines(tmp_path)] == ["DDS0000021"]
    assert json.loads((tmp_path / "sbn_state.json").read_text())["sides"] == {"DDS0000021": "DDS0000020"}


def test_side_record_is_still_dropped(tmp_path):
    side = rec(22, lvl="2", bib="a", parent="0000020")
    runner = FakeRunner({year_query("Odeon", 1930): [side], "@attr 1=1032 DDS0000020": []})
    run(runner, tmp_path)
    assert lines(tmp_path) == []
    assert json.loads((tmp_path / "sbn_state.json").read_text())["sides"] == {"DDS0000022": "DDS0000020"}


def test_album_disc_out_of_scope_is_dropped(tmp_path):
    disc = rec(23, lvl="2", scope=False, parent="0000020", link="461")
    runner = FakeRunner({year_query("Odeon", 1930): [disc]})
    run(runner, tmp_path)
    assert lines(tmp_path) == []


def test_side_record_whose_disc_arrived_is_not_refetched(tmp_path):
    runner = FakeRunner({year_query("Odeon", 1930): [rec(10), rec(11, lvl="2", bib="a", parent="0000010")]})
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


def test_short_page_stops(tmp_path):
    q = year_query("Odeon", 1930)
    runner = FakeRunner({q: [rec(i) for i in range(120)]}, short_at={(q, 51): 2})
    with pytest.raises(HarvestGap, match=r"Odeon.*1930.*51"):
        run(runner, tmp_path)
    assert json.loads((tmp_path / "sbn_state.json").read_text())["current"] == {"query": q, "next": 51}


def test_short_page_retried_once(tmp_path):
    q = year_query("Odeon", 1930)
    runner = FakeRunner({q: [rec(i) for i in range(120)]}, short_at={(q, 51): 1})
    run(runner, tmp_path)
    assert len(lines(tmp_path)) == 120


def test_grown_result_set_restarts_the_query(tmp_path):
    # Counted 100, but by the time of paging SBN has 120: page again from 1 with the new total.
    q = year_query("Odeon", 1930)
    runner = FakeRunner({q: [rec(i) for i in range(120)]}, counted={q: 100})
    report = run(runner, tmp_path)
    assert len(lines(tmp_path)) == 120
    assert [s for qq, s in runner.fetches if qq == q] == [1, 1, 51, 101]
    assert json.loads((tmp_path / "sbn_state.json").read_text())["hits"][q] == 120
    assert report["Odeon"]["years_sum"] == 120


def test_shrunken_result_set_does_not_stick_on_resume(tmp_path):
    # A stale count of 120 against 100 records left: the run finishes instead of a permanent gap.
    q = year_query("Odeon", 1930)
    runner = FakeRunner({q: [rec(i) for i in range(100)]}, counted={q: 120})
    run(runner, tmp_path)
    assert len(lines(tmp_path)) == 100
    assert (tmp_path / "sbn_done.json").exists()


def test_dedup_holds_across_a_resumed_run(tmp_path):
    odeon, gramm = year_query("Odeon", 1930), year_query("Grammofono", 1930)
    shared = [rec(i) for i in range(60)]
    runner = FakeRunner({odeon: shared, gramm: shared + [rec(99)]}, empty_at={(gramm, 51): 2})
    with pytest.raises(HarvestGap):
        run(runner, tmp_path, labels=("Odeon", "Grammofono"))
    run(FakeRunner({odeon: shared, gramm: shared + [rec(99)]}), tmp_path, labels=("Odeon", "Grammofono"))
    ids = [r["cf"]["001"] for r in lines(tmp_path)]
    assert len(ids) == len(set(ids)) == 61


def test_new_run_removes_an_old_done_marker(tmp_path):
    # Until the run finishes, an upload must not take the growing records file as complete.
    q = year_query("Odeon", 1930)
    (tmp_path / "sbn_done.json").write_text("{}")
    runner = FakeRunner({q: [rec(i) for i in range(120)]}, empty_at={(q, 51): 2})
    with pytest.raises(HarvestGap):
        run(runner, tmp_path)
    assert not (tmp_path / "sbn_done.json").exists()


def test_deep_bucket_is_split_by_bid_prefix(tmp_path):
    # Columbia 1900 has 4,368 hits: paging that deep nears the server's timeout.
    q = year_query("Odeon", 1930)
    records = [rec(i) for i in range(25)] + [rec(i, pole="MUS") for i in range(5)]
    runner = FakeRunner({q: records})
    run(runner, tmp_path, bucket_limit=10)
    fetched = {qq for qq, _ in runner.fetches}
    assert q not in fetched
    assert prefix_query(q, "M") in fetched
    assert all(runner.total(qq) <= 10 for qq in fetched)
    assert len(lines(tmp_path)) == 30


def test_bid_split_that_misses_records_stops(tmp_path):
    # A BID outside 0-9 A-Z is found by no prefix: stop instead of losing it.
    q = year_query("Odeon", 1930)
    records = [rec(i) for i in range(12)] + [rec(1, pole="dds")]
    with pytest.raises(HarvestGap, match=r"BID"):
        run(FakeRunner({q: records}), tmp_path, bucket_limit=10)


def _old_harvest(tmp_path, listed, kept):
    """An old harvest folder: the kept records, a state listing the level-2 IDs, a done marker."""
    old = tmp_path / "old"
    old.mkdir()
    (old / "sbn_records.jsonl").write_text("".join(json.dumps(r) + "\n" for r in kept), encoding="utf-8")
    (old / "sbn_state.json").write_text(json.dumps({"done": [], "sides": {b: "DDS0000001" for b in listed}}),
                                        encoding="utf-8")
    (old / "sbn_done.json").write_text(json.dumps({"records": len(kept), "date": "2026-12-13", "labels": ["Odeon"],
                                                   "years": [1930, 1931], "report": {"Odeon": {"kept": 1}}}),
                                       encoding="utf-8")
    return old


def _listed_runner():
    disc = rec(31, lvl="2", parent="0000001", link="461")
    side = rec(32, lvl="2", bib="a", parent="0000001")
    return FakeRunner({"@attr 1=1032 DDS0000031": [disc], "@attr 1=1032 DDS0000032": [side],
                       "@attr 1=1032 DDS0000033": [rec(33, lvl="2", parent="0000001", link="461")]})


def test_fetch_listed_adds_only_the_discs(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031", "DDS0000032", "DDS0000033"], [rec(1), rec(33, lvl="2")])
    runner = _listed_runner()
    added = fetch_listed(runner, old, tmp_path / "new", pause=0, sleep=lambda s: None)
    assert added == 1
    assert [bid(r) for r in lines(tmp_path / "new")] == ["DDS0000001", "DDS0000033", "DDS0000031"]
    assert [q for q, _ in runner.fetches] == ["@attr 1=1032 DDS0000031", "@attr 1=1032 DDS0000032"]


def test_fetch_listed_leaves_old_folder_untouched(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031"], [rec(1)])
    before = {p.name: p.read_bytes() for p in old.iterdir()}
    fetch_listed(_listed_runner(), old, tmp_path / "new", pause=0, sleep=lambda s: None)
    assert {p.name: p.read_bytes() for p in old.iterdir()} == before


class _Stop(Exception):
    pass


def test_fetch_listed_resumes_without_refetching(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031", "DDS0000032", "DDS0000033"], [rec(1)])
    first = _listed_runner()
    real = first.fetch

    def failing(query, start, count):
        if len(first.fetches) == 1:
            raise _Stop
        return real(query, start, count)

    first.fetch = failing
    with pytest.raises(_Stop):
        fetch_listed(first, old, tmp_path / "new", pause=0, sleep=lambda s: None)
    assert not (tmp_path / "new" / "sbn_done.json").exists()
    second = _listed_runner()
    fetch_listed(second, old, tmp_path / "new", pause=0, sleep=lambda s: None)
    requested = [q for q, _ in first.fetches + second.fetches]
    assert requested.count("@attr 1=1032 DDS0000031") == 1
    assert sorted(bid(r) for r in lines(tmp_path / "new")) == ["DDS0000001", "DDS0000031", "DDS0000033"]


def test_fetch_listed_writes_done_marker_with_supplement_date(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031"], [rec(1)])
    fetch_listed(_listed_runner(), old, tmp_path / "new", pause=0, sleep=lambda s: None)
    done = json.loads((tmp_path / "new" / "sbn_done.json").read_text())
    assert done["records"] == 2
    assert done["supplement_of"] == "2026-12-13"
    assert done["labels"] == ["Odeon"] and done["years"] == [1930, 1931] and "Odeon" in done["report"]


def test_fetch_listed_limit_stops_without_done_marker(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031", "DDS0000032"], [rec(1)])
    runner = _listed_runner()
    fetch_listed(runner, old, tmp_path / "new", pause=0, limit=1, sleep=lambda s: None)
    assert len(runner.fetches) == 1
    assert not (tmp_path / "new" / "sbn_done.json").exists()


def test_fetch_listed_refuses_the_old_folder_as_output(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031"], [rec(1)])
    with pytest.raises(ValueError, match="differ"):
        fetch_listed(_listed_runner(), old, old, pause=0, sleep=lambda s: None)
    with pytest.raises(ValueError, match="differ"):
        fetch_listed(_listed_runner(), old, old / ".." / "old", pause=0, sleep=lambda s: None)


def test_fetch_listed_refuses_a_foreign_harvest_in_the_output(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031"], [rec(1)])
    new = tmp_path / "new"
    new.mkdir()
    (new / "sbn_records.jsonl").write_text(json.dumps(rec(5)) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not a supplement"):
        fetch_listed(_listed_runner(), old, new, pause=0, sleep=lambda s: None)
    (new / "sbn_state.json").write_text(json.dumps({"done": [], "sides": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="not a supplement"):
        fetch_listed(_listed_runner(), old, new, pause=0, sleep=lambda s: None)
    assert len(lines(new)) == 1


def test_fetch_listed_refuses_an_unfinished_old_harvest(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031"], [rec(1)])
    (old / "sbn_done.json").unlink()
    with pytest.raises(ValueError, match="unfinished"):
        fetch_listed(_listed_runner(), old, tmp_path / "new", pause=0, sleep=lambda s: None)
    assert not (tmp_path / "new").exists()


def test_fetch_listed_hit_without_record_is_retried_then_stops(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031", "DDS0000032"], [rec(1)])
    runner = _listed_runner()
    runner.empty_at[("@attr 1=1032 DDS0000031", 1)] = 1
    fetch_listed(runner, old, tmp_path / "new", pause=0, sleep=lambda s: None)
    assert [q for q, _ in runner.fetches].count("@attr 1=1032 DDS0000031") == 2
    assert "DDS0000031" in [bid(r) for r in lines(tmp_path / "new")]
    (tmp_path / "x").mkdir()
    old2 = _old_harvest(tmp_path / "x", ["DDS0000031"], [rec(1)])
    stuck = _listed_runner()
    stuck.empty_at[("@attr 1=1032 DDS0000031", 1)] = 5
    with pytest.raises(HarvestGap, match="DDS0000031"):
        fetch_listed(stuck, old2, tmp_path / "x" / "new", pause=0, sleep=lambda s: None)
    state = json.loads((tmp_path / "x" / "new" / "sbn_state.json").read_text())
    assert "DDS0000031" not in state["album_ids_done"]
    assert not (tmp_path / "x" / "new" / "sbn_done.json").exists()


def test_fetch_listed_starts_from_the_old_state(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031"], [rec(1)])
    state = json.loads((old / "sbn_state.json").read_text())
    state.update({"done": ["some query"], "hits": {"some query": 3}, "kept": {"Odeon": 1}})
    (old / "sbn_state.json").write_text(json.dumps(state), encoding="utf-8")
    fetch_listed(_listed_runner(), old, tmp_path / "new", pause=0, sleep=lambda s: None)
    new = json.loads((tmp_path / "new" / "sbn_state.json").read_text())
    assert "some query" in new["done"] and new["hits"] == {"some query": 3} and new["kept"] == {"Odeon": 1}
    assert "supplement_of_dir" in new


@pytest.mark.parametrize("extra", [["--labels", "x.txt"], ["--years", "1900-1910"], ["--report-labels"]])
def test_fetch_album_discs_cannot_be_combined_with_label_options(tmp_path, extra):
    with pytest.raises(SystemExit) as e:
        main([str(tmp_path / "new"), "--fetch-album-discs", str(tmp_path / "old"), *extra])
    assert e.value.code == 2


def test_fetch_listed_fetches_ids_the_old_harvest_fetched_and_dropped(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031"], [rec(1)])
    state = json.loads((old / "sbn_state.json").read_text())
    state["done"] = ["@attr 1=1032 DDS0000031"]
    (old / "sbn_state.json").write_text(json.dumps(state), encoding="utf-8")
    runner = _listed_runner()
    assert fetch_listed(runner, old, tmp_path / "new", pause=0, sleep=lambda s: None) == 1
    assert [q for q, _ in runner.fetches] == ["@attr 1=1032 DDS0000031"]


def test_fetch_listed_resume_refuses_another_old_folder(tmp_path):
    old = _old_harvest(tmp_path, ["DDS0000031"], [rec(1)])
    fetch_listed(_listed_runner(), old, tmp_path / "new", pause=0, limit=0, sleep=lambda s: None)
    other = tmp_path / "other"
    other.mkdir()
    old2 = _old_harvest(other, ["DDS0000031"], [rec(1)])
    with pytest.raises(ValueError, match="supplement of"):
        fetch_listed(_listed_runner(), old2, tmp_path / "new", pause=0, sleep=lambda s: None)

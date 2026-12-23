# Catalogue-wide quality sample (#261): allocation, intervals and scoring, without a database.

import pytest

from catalogue.quality_sample import allocate, format_rates, order_key, score, wilson


def test_allocation_is_proportional_and_sums_to_size():
    cells = {("undated", "generic", "discogs"): 600, ("1940+", "decca", "dnb"): 300, ("to 1919", "pathe", "dnb"): 100}
    quota = allocate(cells, 10)
    assert quota == {("undated", "generic", "discogs"): 6, ("1940+", "decca", "dnb"): 3, ("to 1919", "pathe", "dnb"): 1}


def test_allocation_gives_remainders_to_the_largest_fractions():
    quota = allocate({"a": 5, "b": 3, "c": 2}, 3)   # exact 1.5, 0.9, 0.6
    assert sum(quota.values()) == 3
    assert quota == {"a": 1, "b": 1, "c": 1}


def test_allocation_never_exceeds_the_population():
    assert allocate({"a": 2, "b": 1}, 10) == {"a": 2, "b": 1}
    assert allocate({}, 5) == {}


def test_order_key_is_deterministic_and_depends_on_seed():
    assert order_key("s", 1) == order_key("s", 1)
    assert order_key("s", 1) != order_key("t", 1)


@pytest.mark.parametrize("wrong,n,low,high", [(0, 120, 0.0, 0.031), (1, 120, 0.001, 0.046), (6, 120, 0.023, 0.105)])
def test_wilson_interval(wrong, n, low, high):
    lo, hi = wilson(wrong, n)
    assert lo == pytest.approx(low, abs=0.001) and hi == pytest.approx(high, abs=0.001)


def test_wilson_of_nothing():
    assert wilson(0, 0) == (0.0, 0.0)


def line(rid, kind, verdict="ok", status="", era="undated", key="k", reason=""):
    return {"batch": "1", "recording_id": str(rid), "era": era, "family": "generic", "source": "discogs",
            "kind": kind, "key": key, "label": f"{kind} {key}", "data": "{}", "link": "", "status": status,
            "verdict": verdict, "reason": reason, "note": ""}


def rate(result, measure, stratum="all"):
    return next(r for r in result["rates"] if r.measure == measure and r.stratum == stratum)


def test_score_counts_recordings_per_measure_with_applicable_denominator():
    lines = [
        line(0, "recording", ""),                                   # context line: never counted
        line(1, "entry"), line(1, "work", "wrong", reason="other_piece"), line(1, "person"),
        line(1, "person", "wrong", key="p2"),                       # wrong without a reason: wrong person
        line(2, "entry", era="1940+"), line(2, "person", "wrong", era="1940+", reason="mixed,wrong_name"),
        line(3, "entry", "wrong"), line(3, "disc", "wrong"), line(3, "person", "wrong", reason="wrong_role"),
    ]
    result = score(lines)
    assert (rate(result, "matrix").n, rate(result, "matrix").wrong) == (3, 1)
    assert (rate(result, "work").n, rate(result, "work").wrong) == (1, 1)        # only recording 1 has a work
    assert (rate(result, "person").n, rate(result, "person").wrong) == (3, 1)    # a mixed or role error is not
    assert (rate(result, "merge").n, rate(result, "merge").wrong) == (3, 2)      # mixed person + wrong disc
    assert (rate(result, "role").n, rate(result, "role").wrong) == (3, 1)
    assert (rate(result, "name").n, rate(result, "name").wrong) == (3, 1)
    assert rate(result, "matrix", "era=1940+").n == 1
    assert result["invalid"] == [] and result["to_check"] == []


def test_score_reports_open_items_fixed_and_invalid_verdicts():
    lines = [line(1, "entry", ""), line(2, "entry", "unsure"), line(3, "entry", "yes"),
             line(5, "person", "wrong", reason="typo"),
             line(4, "work", "wrong", status="gone"), line(4, "entry", "ok", status="same")]
    result = score(lines)
    matrix = rate(result, "matrix")
    assert (matrix.n, matrix.wrong, matrix.unsure, matrix.unchecked) == (4, 0, 1, 1)
    assert [l["recording_id"] for l in result["fixed"]] == ["4"]
    assert not any(r.measure == "work" for r in result["rates"])                # gone items are not scored
    assert [(l["verdict"], l["reason"]) for l in result["invalid"]] == [("yes", ""), ("wrong", "typo")]
    assert [l["recording_id"] for l in result["to_check"]] == ["1"]


def test_criterion_is_met_only_when_everything_is_checked():
    def verdict_of(lines, measure="matrix"):
        row = next(r for r in format_rates(score(lines)).splitlines() if r.startswith(f"{measure:<8} all"))
        return row.split()[-1]
    assert verdict_of([line(1, "entry", "")]) == "incomplete"
    assert verdict_of([line(1, "entry", "ok")]) == "meets"
    assert verdict_of([line(1, "entry", "wrong"), line(2, "entry", "")]) == "FAILS"
    assert verdict_of([line(1, "person", "wrong", reason="wrong_role")], "role") == "info"

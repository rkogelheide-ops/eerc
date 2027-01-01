# The rates of the pilot and the decision per task.

import pytest

from pilot.ask import MatchSet, Verdict
from pilot.model import Key, write_lines
from pilot.score import _result, alike_joined, capped, decide, gnd_choice, interval, judged, match_rate, pair_states, report, rule_states


@pytest.mark.parametrize("wrong, result", [(0, "go on"), (4, "go on"), (5, "measure more"), (11, "measure more"), (12, "drop or change"),
                                           (200, "drop or change")])
def test_decision_on_200(wrong, result):
    assert decide(wrong, 200) == result


def test_decision_with_a_small_sample():
    assert decide(0, 12) == "measure more"
    assert decide(0, 0) == "measure more"
    assert decide(6, 12) == "drop or change"


def test_interval_is_exact():
    low, high = interval(4, 200)
    assert low == pytest.approx(0.0055, abs=0.0001) and high == pytest.approx(0.0504, abs=0.0001)
    assert interval(0, 10)[0] == 0 and interval(10, 10)[1] == 1


ROWS = [{"case": c, "task": "discs", "models": m} for c, m in (
    ("1", [["a", True], ["b", True]]), ("2", [["a", True]]), ("3", [["a", True], ["b", False]]), ("4", [["b", True]]))]


def test_one_case_counts_for_both_models():
    answers = {"1": "wrong", "2": "right", "3": "right", "4": "right"}
    assert match_rate(ROWS, answers, "discs", "a", certain=True) == (1, 0, 3)
    assert match_rate(ROWS, answers, "discs", "b", certain=True) == (1, 0, 2)
    assert match_rate(ROWS, answers, "discs", "b", certain=False) == (0, 0, 1)
    assert match_rate(ROWS, answers, "works", "a", certain=True) == (0, 0, 0)


def test_undecidable_counts_as_wrong_and_apart():
    assert match_rate(ROWS, {"1": "undecidable", "2": "wrong", "3": "right"}, "discs", "a", certain=True) == (2, 1, 3)


def test_cases_without_a_review_do_not_count():
    assert match_rate(ROWS, {"2": "right"}, "discs", "a", certain=True) == (0, 0, 1)


def test_owner_decides_where_they_disagree():
    result = judged({"1": "right", "2": "wrong"}, {"2": "right"}, ["2"])
    assert result.answers == {"1": "right", "2": "right"} and result.trusted


@pytest.mark.parametrize("errors, trusted", [(0, True), (1, False)])
def test_untrusted_agent(errors, trusted):
    agent = {str(i): "right" for i in range(25)} | {"x": "wrong"}
    owner = {str(i): "wrong" if i < errors else "right" for i in range(25)} | {"x": "right"}
    assert judged(agent, owner, list(owner)).trusted is trusted


def test_without_the_owner_it_is_not_settled():
    assert judged({"1": "right"}, {}, []).trusted is None


def known(truth, rule=(), candidate=None):
    labels = sorted(truth)
    return Key("works-1", "works", "hard", "main", {}, truth, [[a, b] for i, a in enumerate(labels) for b in labels[i + 1:]],
               candidate or {}, [list(p) for p in rule], {})


TRUTH = {"E1": "A", "E2": "A", "E3": "A", "E4": "B"}


def test_missed_and_unclear_are_apart():
    verdict = Verdict((MatchSet(("E1", "E2"), True, None, "", ()),), ("E3",), ("E4",))
    states = pair_states(known(TRUTH), verdict)
    assert states == {("same", "certain"): 1, ("same", "apart"): 2, ("different", "unclear"): 3}


def test_wrong_match_on_known_groups():
    verdict = Verdict((MatchSet(("E1", "E4"), False, None, "", ()),), ("E2", "E3"), ())
    assert pair_states(known(TRUTH), verdict)["different", "likely"] == 1


def test_simple_rules_are_scored_on_the_same_groups():
    key = known(TRUTH, rule=[("E1", "E2")])
    assert rule_states(key, everything=True) == {("same", "certain"): 3, ("different", "certain"): 3}
    assert rule_states(key, everything=False) == {("same", "certain"): 1, ("same", "apart"): 2, ("different", "apart"): 3}


def test_gnd_choice():
    key = known(TRUTH, candidate={"A": "G1"})
    verdict = Verdict((MatchSet(("E1",), True, "G1", "", ()), MatchSet(("E2", "E4"), True, "G2", "", ())), (), ("E3",))
    assert gnd_choice(key, verdict) == {"right": 1, "wrong": 1, "unclear": 1, "not offered": 1}
    none = Verdict((MatchSet(("E1", "E2"), True, None, "", ()),), ("E3", "E4"), ())
    assert gnd_choice(key, none) == {"none": 2, "unclear": 1, "not offered": 1}


def test_trusted_only_after_all_chosen_cases():
    agent = {"1": "right", "2": "right", "3": "wrong"}
    assert judged(agent, {"3": "wrong"}, ["1", "3"]).trusted is None
    assert judged(agent, {"1": "right", "3": "wrong"}, ["1", "3"]).trusted is True


def test_both_kinds_count_together():
    answers = {"1": "wrong", "2": "right", "3": "right", "4": "right"}
    assert match_rate(ROWS, answers, "discs", "b") == (1, 0, 3)


@pytest.mark.parametrize("decision, wrong, n, result", [
    ("go on", 6, 100, "measure more"), ("go on", 5, 100, "go on"), ("drop or change", 0, 100, "drop or change"), ("go on", 0, 0, "go on")])
def test_known_look_alikes_cap_the_result(decision, wrong, n, result):
    assert capped(decision, wrong, n) == result


def test_joined_look_alikes_count_per_group_unless_the_reviewer_calls_them_right():
    joined, apart = (Verdict((MatchSet(s, True, None, "", ()),), (), ()) for s in (("E1", "E4"), ("E1", "E2")))
    keys = {i: known(TRUTH) for i in ("a", "b", "c", "d")} | {"same": known({"E1": "A", "E2": "A"})}
    answers = {"a": joined, "b": joined, "c": joined, "d": apart, "same": apart}
    rows = [{"case": i, "group": i, "task": "works", "models": [["m", True]], "known": True} for i in ("a", "b", "c")]
    assert alike_joined(rows, {"a": "right", "b": "wrong"}, keys, answers, "m") == (2, 4)      # c is not reviewed yet


def test_known_cases_do_not_count_as_open_ones():
    rows = [{**ROWS[0], "known": True}, ROWS[1]]
    assert match_rate(rows, {"1": "wrong", "2": "right"}, "discs", "a") == (0, 0, 1)


def test_group_is_excused_only_when_every_joined_pair_is_right():
    joined = Verdict((MatchSet(("E1", "E2", "E4"), True, None, "", ()),), ("E3",), ())
    rows = [{"case": c, "group": "a", "task": "works", "models": [["m", True]], "known": True} for c in ("1", "2")]
    keys = {"a": known(TRUTH)}
    assert alike_joined(rows, {"1": "right", "2": "undecidable"}, keys, {"a": joined}, "m") == (1, 1)
    assert alike_joined(rows, {"1": "right"}, keys, {"a": joined}, "m") == (1, 1)
    assert alike_joined(rows, {"1": "right", "2": "right"}, keys, {"a": joined}, "m") == (0, 1)


def test_unusable_answer_is_no_proof_of_caution():
    broken = Verdict((), (), ("E1", "E2", "E3", "E4"), "json")
    assert alike_joined([], {}, {"a": known(TRUTH)}, {"a": broken}, "m") == (0, 0)


@pytest.mark.parametrize("wrong, trusted, start", [(0, True, "go on"), (0, False, "measure more"), (30, False, "drop or change")])
def test_distrust_never_makes_a_result_better(wrong, trusted, start):
    assert _result(wrong, 200, trusted, 0, 80).startswith(start)


def test_report_without_answers_stops(tmp_path):
    write_lines(tmp_path / "groups-test.jsonl", [])
    write_lines(tmp_path / "keys-test.jsonl", [])
    (tmp_path / "draw-test.json").write_text('{"build": 1, "tasks": {}}')
    with pytest.raises(SystemExit, match="no answers"):
        report(tmp_path, "test")

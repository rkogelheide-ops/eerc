# The cases that the reviewing agent and the owner see.

import json

import pytest

from pilot.ask import MatchSet, Verdict
from pilot.model import TASKS, Group, Item, Key
from pilot.review import choose, owner_cases, read_reviews, write_cases


def verdict(*sets, certain=True):
    return Verdict(tuple(MatchSet(tuple(s), certain, None, "secret reason", ()) for s in sets), (), ())


def key(i, kind="open", scored=(("E1", "E2"), ("E1", "E3"), ("E2", "E3")), task="discs"):
    return Key(f"{task}-{i}", task, kind, "main", {f"E{n}": [["dnb", f"{i}{n}"]] for n in (1, 2, 3)}, None, [list(p) for p in scored],
               {}, [], {})


def keys(n, **rest):
    return {k.id: k for k in (key(i, **rest) for i in range(n))}


def both(n, first, second):
    return {"model-a": {f"discs-{i}": first for i in range(n)}, "model-b": {f"discs-{i}": second for i in range(n)}}


def test_one_certain_pair_per_group_and_model():
    rows = choose({"model-a": {f"discs-{i}": verdict(["E1", "E2", "E3"]) for i in range(5)}}, keys(5), seed=1)
    assert len(rows) == 5 == len({r["group"] for r in rows})
    assert all(r["models"] == [["model-a", True]] for r in rows)
    assert len({tuple(r["pair"]) for r in choose({"m": {f"discs-{i}": verdict(["E1", "E2", "E3"]) for i in range(40)}}, keys(40), 1)}) == 3


def test_only_scored_pairs_of_open_groups_are_drawn():
    answers = {"m": {f"discs-{i}": verdict(["E1", "E2"]) for i in range(5)}}
    assert choose(answers, keys(5, scored=[("E1", "E3")]), seed=1) == []
    assert choose(answers, keys(5, kind="known"), seed=1) == []


def test_same_pair_of_two_models_is_one_case():
    rows = choose(both(4, verdict(["E1", "E2", "E3"]), verdict(["E1", "E2", "E3"])), keys(4), seed=1)
    assert len(rows) == 4 and all(r["models"] == [["model-a", True], ["model-b", True]] for r in rows)


def test_certain_for_one_and_likely_for_the_other_is_one_case():
    rows = choose(both(4, verdict(["E1", "E2"]), verdict(["E1", "E2"], certain=False)), keys(4), seed=1)
    assert [r["models"] for r in rows] == [[["model-a", True], ["model-b", False]]] * 4


def test_200_matches_per_task_of_both_kinds():
    chosen = keys(300) | keys(300, task="works")
    answers = {"m": {i: verdict(["E1", "E2"], certain=n % 2 == 0) for n, i in enumerate(chosen)}}
    rows = choose(answers, chosen, seed=1)
    for task in ("discs", "works"):
        mine = [r for r in rows if r["task"] == task]
        assert len(mine) == 200 == len({r["group"] for r in mine})
        assert 70 < sum(r["models"][0][1] for r in mine) < 130


def test_one_pair_per_group_whatever_its_kind():
    sets = (MatchSet(("E1", "E2"), True, None, "", ()), MatchSet(("E3", "E4"), False, None, "", ()))
    chosen = keys(60, scored=(("E1", "E2"), ("E3", "E4")))
    rows = choose({"m": {i: Verdict(sets, (), ()) for i in chosen}}, chosen, seed=1)
    assert len(rows) == 60 and 15 < sum(r["models"][0][1] for r in rows) < 45


def test_fewer_than_200_takes_all():
    assert len(choose({"m": {f"discs-{i}": verdict(["E1", "E2"]) for i in range(12)}}, keys(12), seed=1)) == 12


def test_case_says_nothing_about_model_or_certainty(tmp_path):
    groups = {f"discs-{i}": Group(f"discs-{i}", "discs", tuple(Item(f"E{n}", {"title": "Ramona"}) for n in (1, 2, 3))) for i in range(30)}
    rows = choose({"model-a": {i: verdict(["E1", "E2"]) for i in groups}}, keys(30), seed=1)
    raw = {("dnb", f"{i}{n}"): {"raw title": f"{i}-{n}"} for i in range(30) for n in (1, 2, 3)}
    files = write_cases(tmp_path, "main", rows, groups, keys(30), raw)
    assert [len(f.read_text("utf-8").splitlines()) for f in files] == [25, 5]
    text = "".join(f.read_text("utf-8") for f in files)
    one = json.loads(text.splitlines()[0])
    assert set(one) == {"case", "task", "question", "records"}
    assert not [word for word in ("model", "certain", "secret", "discs-") if word in text]
    row = next(r for r in rows if r["case"] == one["case"])
    number = row["group"].split("-")[1]
    assert one["records"][0]["raw"] == [{"source": "dnb", "external_id": f"{number}1", "payload": {"raw title": f"{number}-1"}}]


@pytest.mark.parametrize("task", TASKS)
def test_reviewer_does_not_get_the_rules_of_the_model(tmp_path, task):
    """Who checks with the model's own rule calls its errors right."""
    name = f"{task}-0"
    groups = {name: Group(name, task, tuple(Item(f"E{n}", {}) for n in (1, 2, 3)))}
    rows = choose({"m": {name: verdict(["E1", "E2"])}}, keys(1, task=task), seed=1)
    (file,) = write_cases(tmp_path, "main", rows, groups, keys(1, task=task), {})
    question = json.loads(file.read_text("utf-8"))["question"]
    assert not [word for word in ("certain\"", "candidate", "enough", "set ") if word in question]


def test_missing_raw_record_is_named(tmp_path):
    groups = {"discs-0": Group("discs-0", "discs", tuple(Item(f"E{n}", {}) for n in (1, 2, 3)))}
    rows = choose({"m": {"discs-0": verdict(["E1", "E2"])}}, keys(1), seed=1)
    (file,) = write_cases(tmp_path, "main", rows, groups, keys(1), {})
    assert json.loads(file.read_text("utf-8"))["records"][0]["raw"][0]["payload"] is None


@pytest.mark.parametrize("bad, expected", [(40, (25, 25)), (10, (10, 25))])
def test_owner_gets_25_and_25(bad, expected):
    answers = {f"b{i}": ("wrong", "undecidable")[i % 2] for i in range(bad)} | {f"r{i}": "right" for i in range(100)}
    chosen = owner_cases(answers, seed=1)
    assert (sum(c[0] == "b" for c in chosen), sum(c[0] == "r" for c in chosen)) == expected
    assert chosen != sorted(chosen, key=lambda c: c[0])         # mixed, so the order tells nothing


def test_every_model_gets_its_200():
    """Each model is sure of other groups, so 200 groups in all would give each of them fewer."""
    chosen = keys(400)
    answers = {"model-a": {f"discs-{i}": verdict(["E1", "E2"]) for i in range(300)},
               "model-b": {f"discs-{i}": verdict(["E1", "E2"]) for i in range(100, 400)}}
    rows = choose(answers, chosen, seed=1)
    assert [sum([m, True] in r["models"] for r in rows) for m in answers] == [200, 200]
    assert len(rows) < 400                  # they share cases where both are sure


def test_answers_are_read_in_any_case_and_unknown_ones_stop(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_text('{"case": "1", "answer": "Right"}\n{"case": "2", "answer": " undecidable "}\n', encoding="utf-8")
    assert read_reviews([path]) == {"1": "right", "2": "undecidable"}
    path.write_text('{"case": "1", "answer": "richtig"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="richtig"):
        read_reviews([path])


def known_alike(i):
    one = key(i, kind="hard", scored=(("E1", "E2"), ("E1", "E3")))
    return Key(**{**one.__dict__, "truth": {"E1": "A", "E2": "A", "E3": "B"}})


def test_joined_look_alikes_are_checked_too():
    """The key can be wrong, so a supposed error is a case like any other."""
    chosen = {k.id: k for k in (known_alike(0), known_alike(1))}
    rows = choose({"m": {"discs-0": verdict(["E1", "E3"]), "discs-1": verdict(["E1", "E2"])}}, chosen, seed=1)
    assert [(r["group"], r["pair"], r["known"]) for r in rows] == [("discs-0", ["E1", "E3"], True)]


def test_every_joined_pair_of_look_alikes_is_a_case():
    chosen = {"discs-0": known_alike(0)}
    rows = choose({"m": {"discs-0": verdict(["E1", "E2", "E3"])}}, chosen, seed=1)
    assert [r["pair"] for r in rows] == [["E1", "E3"]]          # E2 and E3 are not scored
    chosen["discs-0"].scored.append(["E2", "E3"])
    rows = choose({"m": {"discs-0": verdict(["E1", "E2", "E3"])}}, chosen, seed=1)
    assert sorted(r["pair"] for r in rows) == [["E1", "E3"], ["E2", "E3"]]

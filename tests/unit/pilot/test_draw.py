# The group files of the AI pilot (#405): what is sent and what stays hidden are kept apart.

import json
from random import Random

import pytest

from pilot.draw import labelled, sample
from pilot.model import Raw, read_groups, read_keys, write_lines


def raw(name="x", entries=({"t": "a"}, {"t": "b"}), **rest):
    rest.setdefault("scored", [(0, 1)])
    return Raw(kind="hard", entries=list(entries), records=[[("dnb", f"{name}-{i}")] for i in range(len(entries))], **rest)


def test_sample_does_not_depend_on_the_order():
    raws = [raw(str(i)) for i in range(50)]
    chosen = sample(raws, 10, seed=405)
    assert len(chosen) == 10
    assert [r.id for r in chosen] == [r.id for r in sample(raws[::-1], 10, seed=405)]
    assert [r.id for r in chosen] != [r.id for r in sample(raws, 10, seed=406)]


def test_sample_with_too_few_takes_all():
    assert len(sample([raw("1"), raw("2")], 10, seed=1)) == 2


@pytest.mark.parametrize("seed", range(6))
def test_labels_follow_the_shuffle(seed):
    one = raw(entries=[{"t": "a"}, {"t": "b"}, {"t": "c"}], truth={0: "A", 1: "B", 2: "A"}, scored=[(0, 1)], rule=[(0, 2)],
              candidates=[{"t": "ga"}, {"t": "gb"}], candidate_ids=["A", "B"])
    group, key = labelled(one, "works", "test", Random(seed))
    assert [e.label for e in group.entries] == ["E1", "E2", "E3"]
    name = {e.facts["t"]: e.label for e in group.entries}
    assert key.truth == {name["a"]: "A", name["b"]: "B", name["c"]: "A"}
    assert key.records[name["b"]] == [["dnb", "x-1"]]
    assert key.scored == [sorted([name["a"], name["b"]])]
    assert key.rule == [sorted([name["a"], name["c"]])]
    shown = {c.label: c.facts["t"] for c in group.candidates}
    assert {thing: shown[label] for thing, label in key.candidate.items()} == {"A": "ga", "B": "gb"}


def test_group_file_has_no_key_fields(tmp_path):
    group, key = labelled(raw(truth={0: "A", 1: "A"}, hidden={0: ["4711"]}), "works", "test", Random(1))
    write_lines(tmp_path / "g.jsonl", [group])
    assert set(json.loads((tmp_path / "g.jsonl").read_text("utf-8"))) == {"id", "task", "entries", "candidates"}
    assert "hard" not in group.id and "works" in group.id


def test_round_trip_keeps_umlauts_and_cyrillic(tmp_path):
    pair = labelled(raw(entries=[{"t": "Flöte"}, {"t": "Утесов"}], truth={0: "A", 1: "B"}), "works", "main", Random(1))
    write_lines(tmp_path / "g.jsonl", [pair[0]])
    write_lines(tmp_path / "k.jsonl", [pair[1]])
    assert read_groups(tmp_path / "g.jsonl") == [pair[0]]
    assert read_keys(tmp_path / "k.jsonl") == {pair[1].id: pair[1]}
    assert "Утесов" in (tmp_path / "g.jsonl").read_text("utf-8")

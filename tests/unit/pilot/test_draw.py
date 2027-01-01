# The group files of the AI pilot (#405): what is sent and what stays hidden are kept apart.

import json
from random import Random

import pytest

from pilot.draw import _mix, draw, labelled, sample, wanted
from pilot.model import EASY, Raw, read_groups, read_keys, stage, write_lines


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


def test_size_of_each_stage():
    assert wanted("test") == {"known": 10, "open": 10}
    assert wanted("trial") == {"known": 10, "open": 30}
    assert wanted("main") == {"known": 160, "open": 500}


def known_raws():
    for i in range(200):
        for kind, other in (("hard", "A"), ("hard", "B"), (EASY, "A")):
            one = raw(f"{kind}{other}{i}", truth={0: "A", 1: other})
            one.kind = kind
            yield one


@pytest.mark.parametrize("stage, n, counts", [("main", 160, (80, 80, 0)), ("trial", 10, (5, 5, 0)), ("test", 10, (3, 6, 1))])
def test_mix_of_known_groups(stage, n, counts):
    mixed = _mix(list(known_raws()), n, 1, stage)
    alike, easy = sum(len(set(r.truth.values())) > 1 for r in mixed), sum(r.kind == EASY for r in mixed)
    assert (alike, n - alike - easy, easy) == counts


def test_later_draws_share_no_record_with_earlier_ones(catalogue, tmp_path):
    """A new build files one more record under a work: the group gets another ID, but it is the same case."""
    c = catalogue
    for i in range(1, 80, 2):
        for m in (i, i + 1):
            c.record(m)
            c.work(m, f"Ramona {i}", f"k{m}")
            c.mention(m, m, f"Ramona {i}", work=(m, "local"))
    out = tmp_path / "out"
    export, paths = c.open()
    with export:
        draw(export, paths, out, "test", ["works"])
    for i in range(1, 80, 2):
        c.record(1000 + i)
        c.mention(1000 + i, 1000 + i, f"Ramona {i}", work=(i, "local"))
    c.folder = c.folder / "again"
    c.folder.mkdir()
    export, paths = c.open()
    with export:
        draw(export, paths, out, "trial", ["works"])
        draw(export, paths, out, "main", ["works"])
    seen = [{tuple(r) for k in read_keys(out / f"keys-{s}.jsonl").values() for rs in k.records.values() for r in rs}
            for s in ("test", "trial", "main")]
    assert [len(read_keys(out / f"keys-{s}.jsonl")) for s in ("test", "trial")] == [10, 30]
    assert not seen[0] & seen[1] and not (seen[0] | seen[1]) & seen[2]


@pytest.mark.parametrize("stage, there, missing", [("trial", [], "keys-test"), ("main", ["test"], "keys-trial")])
def test_a_draw_needs_the_earlier_keys(catalogue, tmp_path, stage, there, missing):
    for s in there:
        (tmp_path / f"keys-{s}.jsonl").write_text("")
    export, paths = catalogue.open()
    with export, pytest.raises(SystemExit, match=missing):
        draw(export, paths, tmp_path, stage, ["works"])


def test_a_second_trial_draws_new_groups(catalogue, tmp_path):
    for m in range(1, 161):
        catalogue.record(m)
        catalogue.work(m, f"Ramona {m // 2}", f"k{m}")
        catalogue.mention(m, m, f"Ramona {m // 2}", work=(m, "local"))
    (tmp_path / "keys-test.jsonl").write_text("")
    export, paths = catalogue.open()
    with export:
        draw(export, paths, tmp_path, "trial", ["works"])
        draw(export, paths, tmp_path, "trial2", ["works"])
        draw(export, paths, tmp_path, "main", ["works"])
    first, second, main = (set(read_keys(tmp_path / f"keys-{s}.jsonl")) for s in ("trial", "trial2", "main"))
    assert len(first) == len(second) == 30 and not first & second and main and not main & (first | second)


@pytest.mark.parametrize("name, fine", [("main", True), ("trial2", True), ("main-2", False), ("other", False)])
def test_names_of_stages(name, fine):
    if fine:
        assert stage(name) == name
    else:
        with pytest.raises(ValueError):
            stage(name)

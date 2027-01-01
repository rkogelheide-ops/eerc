# The four steps together, with a fake model that calls everything in a group the same.

import json

from pilot.draw import draw
from pilot.model import read_groups, read_keys, read_lines, write_lines
from pilot.review import choose, load_verdicts, write_cases
from pilot.run import answers_file
from pilot.score import report


def test_from_the_draw_to_the_report(catalogue, tmp_path):
    for i in range(1, 60, 2):
        for m, source in ((i, "dnb"), (i + 1, "discogs")):
            catalogue.record(m, source, ("odeon", f"O-{i}"), disc=i if i < 30 else m)
            catalogue.mention(m, m, f"Ramona {i}", matrix=f"Be {m}000")
        if i < 30:
            catalogue.pairs.append((i, i + 1, "join", True, True))
    export, paths = catalogue.open()
    out = tmp_path / "out"
    with export:
        draw(export, paths, out, "test", ["discs"])
    groups, keys = {g.id: g for g in read_groups(out / "groups-test.jsonl")}, read_keys(out / "keys-test.jsonl")
    same = {"certainty": "certain", "candidate": "none", "reason": "", "facts": []}
    write_lines(answers_file(out, "claude-haiku-5-5"), (
        {"id": g.id, "stage": "test", "version": "2", "stop_reason": "end_turn" if i else "max_tokens", "input_tokens": 2000, "output_tokens": 1000,
         "text": json.dumps({"sets": [{"entries": [e.label for e in g.entries], **same}], "separate": [], "unclear": []})}
        for i, g in enumerate(sorted(groups.values(), key=lambda g: keys[g.id].kind))))     # the first known one is cut off
    rows = choose(load_verdicts(out, "test", groups), keys, seed=1)
    assert len(rows) == 10
    write_lines(out / "cases-key-test.jsonl", rows)
    (file,) = write_cases(out, "test", rows, groups, keys, {})
    write_lines(out / "reviews-test-1.jsonl", ({"case": c["case"], "answer": "wrong" if i < 9 else "right", "evidence": ""}
                                                for i, c in enumerate(read_lines(file))))
    text = report(out, "test")
    assert "drop or change (provisional: the owner has not checked all chosen cases)" in text
    assert "9 of 10 = 90.0 %" in text
    assert "| claude-haiku-5-5, known | 10 | 90.0 % (55.5 to 99.7 %) | 0.0 % (0.0 to 30.8 %) | 10.0 % (0.3 to 44.5 %) |" in text
    assert "| claude-haiku-5-5 | max_tokens | 2 |" in text
    assert "$0.00035" in text
    assert "0 of 0 chosen cases checked by the owner" in text and "10 of 10 cases reviewed" in text
    assert "10 groups with a match, 10 reviewed" in text
    assert "| 10 to 15 |" in text           # 10 of 10 settled: at least 69 % of the 15 open groups

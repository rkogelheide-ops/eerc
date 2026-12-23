import json

from catalogue.quality_sample.rows import Row
from catalogue.quality_sample.verdicts import VerdictFile, format_rates, open_rows, rest_right, score, wilson


def row(key, kind="person", linked=1):
    return Row(key=key, kind=kind, label="P1", where="", text="", linked_id=linked, linked_name=None,
               linked_detail="", shown_as="", why="", candidates=())


def test_last_click_wins_and_file_stays_json(tmp_path):
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "k", verdict="right"); f.set_item(1, "k", verdict="wrong", reason="other singer")
    f.set_note(1, "name in 511 not read")
    again = VerdictFile(tmp_path / "v.json").get(1)
    assert again["items"]["k"] == {"verdict": "wrong", "reason": "other singer"} and again["note"] == "name in 511 not read"
    assert not list(tmp_path.glob("*.tmp"))
    assert set(json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))["recordings"]) == {"1"}


def test_a_new_verdict_drops_fields_of_the_old_one(tmp_path):
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "k", verdict="should", target=7)
    f.set_item(1, "k", verdict="right")
    assert f.get(1)["items"]["k"] == {"verdict": "right"}
    f.set_item(1, "k", role_ok=False)           # an info tick keeps the verdict
    assert f.get(1)["items"]["k"] == {"verdict": "right", "role_ok": False}


def test_changed_link_is_to_check_and_gone_wrong_is_fixed(tmp_path):
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "person|dnb|1|x|Weber|35", verdict="wrong")
    rows = [row("person|dnb|1|x|Weber|36")]
    assert open_rows(rows, f.get(1)) == ["person|dnb|1|x|Weber|36"]
    assert score([(1, rows)], f)["fixed"] == ["person|dnb|1|x|Weber|35"]


def test_rest_right_fills_only_open_rows(tmp_path):
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "a", verdict="wrong")
    assert rest_right([row("a"), row("b")], f.get(1)) == {"b": {"verdict": "right"}}


def test_rates_split_wrong_and_missed_and_drop_unsure(tmp_path):
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "a", verdict="right"); f.set_item(1, "b", verdict="should", target=7)
    f.set_item(2, "c", verdict="unsure")
    f.set_item(3, "d", verdict="mixed")
    r = score([(1, [row("a"), row("b", linked=None)]), (2, [row("c")]), (3, [row("d")])], f)
    assert r["person"]["wrong"][:2] == (0, 2) and r["person"]["missed"][:2] == (1, 2)   # spec: recordings with a name
    assert r["person"]["unsure"] == 1 and r["mixed_page"]["wrong"][:2] == (1, 2)


def test_info_ticks_duplicates_and_to_check(tmp_path):
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "a", verdict="right", role_ok=False)
    f.set_item(1, "b", verdict="should", target=7, duplicate=True)
    r = score([(1, [row("a"), row("b", linked=None), row("e", kind="entry")])], f)
    assert r["role_info"]["wrong"][:2] == (1, 1) and r["name_info"]["wrong"][:2] == (0, 1)
    assert r["duplicates"] == [(1, "b")] and r["to_check"] == 1
    assert "person" in format_rates(r) and "%" in format_rates(r)


def test_wilson_matches_known_values():
    lo, hi = wilson(0, 120)
    assert lo == 0 and round(hi, 3) == 0.031


def test_unchecked_recordings_stay_out_of_the_rates(tmp_path):
    # Only recording 1 is checked: recording 2 must not dilute the rate, and no measure may pass.
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "a", verdict="wrong")
    r = score([(1, [row("a")]), (2, [row("b")])], f)
    assert r["person"]["wrong"][:2] == (1, 1) and r["person"]["unchecked"] == 1
    assert "incomplete" in format_rates(r).splitlines()[2] and "pass" not in format_rates(r).splitlines()[2]


def test_foreign_data_is_its_own_measure(tmp_path):
    # A credit or work of another side: counted as foreign data, not as a wrong person or role.
    f = VerdictFile(tmp_path / "v.json")
    f.set_item(1, "a", verdict="foreign", role_ok=False); f.set_item(1, "b", verdict="right")
    f.set_item(2, "w", verdict="foreign")
    f.set_item(3, "c", verdict="right"); f.set_item(3, "x", verdict="right")
    r = score([(1, [row("a"), row("b")]), (2, [row("w", kind="work")]),
               (3, [row("c"), row("x", kind="work")])], f)
    assert r["foreign"]["wrong"][:2] == (2, 3)
    assert r["person"]["wrong"][:2] == (0, 2) and r["person"]["missed"][:2] == (0, 2)
    assert r["work"]["wrong"][:2] == (0, 2)
    assert r["role_info"]["wrong"][:2] == (0, 2)       # the foreign row does not count twice
    assert any(line.startswith("foreign") and "FAIL" in line for line in format_rates(r).splitlines())

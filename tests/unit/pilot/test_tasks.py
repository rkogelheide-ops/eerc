# The groups of the four tasks: what belongs in, what is scored, and that no answer is shown.

import json

import pytest

from pilot.draw import draw, leaks
from pilot.model import HARD, Raw, read_groups, read_keys
from pilot.tasks import discs, persons, recordings, works


def groups(find, catalogue):
    export, paths = catalogue.open()
    with export:
        return list(find(export, paths, seed=1, limit=50))


def texts(raw):
    return json.dumps([raw.entries, raw.candidates], ensure_ascii=False)


@pytest.fixture
def hard_work(catalogue):
    """Entry 1 names no composer; its matrix is that of entry 2, which is linked to the GND work of Winkler."""
    c = catalogue
    c.work(10, "Drei alte Linden", "winkler", origin="gnd")
    c.work(11, "Drei alte Linden", "meier", origin="gnd")
    c.work(12, "Drei alte Linden", "balz")
    for record, source in ((1, "sbn"), (2, "dnb"), (3, "discogs"), (4, "bnf")):
        c.record(record, source)
    c.mention(1, 1, "Drei alte Linden", ("Anna Alt", "vocal", None), recording=70, matrix="ORA 4711", work=(12, "local"))
    c.mention(2, 2, "Drei alte Linden", ("Hans Winkler", "composer", None), recording=70, matrix="ORA 4711",
              work=(10, "composer_exact"))
    c.mention(3, 3, "Drei alte Linden", ("Hans Winkler", "composer", None), recording=71, matrix="B 99", work=(10, "composer_exact"))
    c.mention(4, 4, "Drei alte Linden", ("Max Meier", "composer", None), recording=72, matrix="C 98", work=(11, "composer_exact"))
    return c


def test_hard_work_proof_is_not_shown(hard_work):
    (one,) = [g for g in groups(works.known_groups, hard_work) if g.kind == HARD]
    assert [r for r in one.records] == [[("sbn", "1")], [("discogs", "3")], [("bnf", "4")]]     # not the proving entry 2
    assert "4711" not in json.dumps(one.entries[1:]) and "link" not in texts(one)
    assert one.truth[0] == one.truth[1] != one.truth[2]


def test_work_candidates_hold_the_right_gnd_work(hard_work):
    (one,) = [g for g in groups(works.known_groups, hard_work) if g.kind == HARD]
    assert one.truth[0] in one.candidate_ids
    assert {c["composer"] for c in one.candidates} == {"Winkler, Hans", "Meier, Hans"}


def test_work_candidates_are_at_most_ten(catalogue):
    for i in range(15):
        catalogue.work(100 + i, "Abendlied", f"komponist{i}", origin="gnd")
    for i in (0, 1):
        catalogue.record(i)
        catalogue.mention(i, i, "Abendlied", work=(100 + i, "title_only"))
    (one,) = groups(works.open_groups, catalogue)
    assert len(one.candidates) == 10


def test_open_works_share_a_title_and_generic_titles_are_left_out(catalogue):
    for i, title in enumerate(("Der Abend", "Abend", "Lullaby", "Lullaby"), 1):
        catalogue.record(i)
        catalogue.work(i, title, f"k{i}")
        catalogue.mention(i, i, title, work=(i, "local"))
    (one,) = groups(works.open_groups, catalogue)
    assert [e["titles"] for e in one.entries] == [["Der Abend"], ["Abend"]]
    assert one.scored == [(0, 1)]


def disc(c, record, source, disc_id, matrix, title="Ramona"):
    c.record(record, source, ("odeon", "O-1"), disc=disc_id)
    c.mention(record, record, title, side="A", matrix=matrix)


def test_open_disc_scores_only_pairs_kept_apart(catalogue):
    for record, source, disc_id in ((1, "dnb", 5), (2, "discogs", 5), (3, "bnf", 6), (4, "discogs", 7)):
        disc(catalogue, record, source, disc_id, f"M {record}")
    (one,) = groups(discs.open_groups, catalogue)
    name = {records[0][1]: i for i, records in enumerate(one.records)}
    assert {frozenset(p) for p in one.scored} == {frozenset((name[a], name[b])) for a, b in
                                                  (("1", "3"), ("2", "3"), ("1", "4"), ("3", "4"))}   # not 2-4: one source


def test_open_disc_shows_contradicting_matrices(catalogue):
    disc(catalogue, 1, "dnb", 5, "30-1234")
    disc(catalogue, 2, "discogs", 6, "Be 9999")
    (one,) = groups(discs.open_groups, catalogue)
    assert "30-1234" in texts(one) and "Be 9999" in texts(one) and one.truth is None


def test_known_disc_hides_all_matrices(catalogue):
    disc(catalogue, 1, "dnb", 5, "Be 9999")
    disc(catalogue, 2, "discogs", 5, "BE 9999-2")
    catalogue.pairs = [(1, 2, "join", True, True), (1, 2, "join_titles", True, True)]
    (one,) = groups(discs.known_groups, catalogue)
    assert "9999" not in texts(one) and "matrix" not in texts(one)
    assert one.truth[0] == one.truth[1]
    assert set(one.hidden[0]) == {"Be 9999", "BE 9999-2"}


def test_person_entries_come_from_different_sources(catalogue):
    catalogue.person(1, "Franz Huber", gnd="118000001", birth="1880")
    for record, source in ((1, "dnb"), (2, "discogs"), (3, "discogs")):
        catalogue.record(record, source)
        catalogue.mention(record, record, f"Lied {record}", ("Franz Huber", "vocal", 1), ("Otto Ott", "instrumental", None))
    (one,) = groups(persons.known_groups, catalogue)
    assert [e["sources"] for e in one.entries] == [["discogs"], ["dnb"]]
    assert one.truth[0] == one.truth[1] and one.rule == [(0, 1)]
    assert [e.get("birth") for e in one.entries] == [None, "1880"]      # equal dates on both would give it away
    assert "118000001" not in texts(one)
    assert one.entries[1]["titles"] == [{"title": "Lied 1", "with": ["Otto Ott"]}]


@pytest.mark.parametrize("source, known", [("discogs", 1), ("sbn", 0)])
def test_namesakes_are_known_only_where_discogs_tells_them_apart(catalogue, source, known):
    catalogue.record(1, source)
    for person, gnd in ((1, "118000001"), (2, "118000002")):
        catalogue.person(person, "Franz Huber", gnd=gnd)
        catalogue.mention(person, 1, f"Lied {person}", ("Franz Huber", "vocal", person))
    found = groups(persons.known_groups, catalogue)
    assert [len(set(one.truth.values())) for one in found] == [2] * known and not any(one.rule for one in found)
    (opened,) = groups_again(persons.open_groups, catalogue)
    assert opened.scored == [(0, 1)] and opened.truth is None


def test_two_ids_from_two_sources_do_not_prove_two_persons(catalogue):
    """Tchaikovsky has one ID in SLUB and another one elsewhere: no known answer."""
    for person, source in ((1, "slub"), (2, "bnf")):
        catalogue.record(person, source)
        catalogue.person(person, "Petr Čajkovskij", gnd=f"11800000{person}")
        catalogue.mention(person, person, "Nussknacker", ("Petr Čajkovskij", "composer", person))
    assert groups(persons.known_groups, catalogue) == []


def groups_again(find, catalogue):
    catalogue.folder = catalogue.folder / "again"
    catalogue.folder.mkdir()
    return groups(find, catalogue)


def sung(c, mention, recording=None, matrix=None, source="discogs"):
    c.record(mention, source, ("odeon", f"O-{mention}"))
    c.mention(mention, mention, "Ramona mia", ("Anna", "vocal", 1), ("Bert", "vocal", 2), recording=recording, matrix=matrix)


@pytest.fixture
def singers(catalogue):
    catalogue.person(1, "Anna")
    catalogue.person(2, "Bert")
    return catalogue


def test_recording_group_appears_once_for_two_shared_performers(singers):
    sung(singers, 1, 70, "Be 1111")
    sung(singers, 2)
    (one,) = groups(recordings.open_groups, singers)
    assert one.scored == [(0, 1)]


def test_open_recording_scores_only_pairs_with_an_entry_without_recording(singers):
    sung(singers, 1, 70, "Be 1111")
    sung(singers, 2, 71, "Be 2222")
    sung(singers, 3)
    (one,) = groups(recordings.open_groups, singers)
    assert one.scored == [(0, 2), (1, 2)]


def test_recording_scores_only_pairs_with_the_hidden_entry(singers):
    for mention, recording in ((1, 70), (2, 70), (3, 71)):
        sung(singers, mention, recording, f"Be {recording}00")
    (one,) = groups(recordings.known_groups, singers)
    (bare,) = [i for i, e in enumerate(one.entries) if "matrix" not in e]
    assert sorted(one.scored) == sorted(tuple(sorted((bare, i))) for i in range(3) if i != bare)
    assert list(one.hidden) == [bare]


def test_an_unknown_artist_is_no_shared_performer(catalogue):
    catalogue.person(9, "Anonymous", kind="placeholder")
    for i, singer in ((1, "Elsie Carlisle"), (2, "Harry Roy")):
        catalogue.record(i)
        catalogue.mention(i, i, "The Umbrella Man", (singer, "vocal", None), ("Unknown Artist", "performer", 9))
    assert groups(recordings.open_groups, catalogue) == []


def test_recording_shows_the_year_of_discogs(singers):
    sung(singers, 1)
    sung(singers, 2, source="dnb")
    singers.discogs = [{"id": "1", "released": "1928"}]
    (one,) = groups(recordings.open_groups, singers)
    assert [e.get("released") for e in one.entries] == ["1928", None]


@pytest.mark.parametrize("n, found, large", [(12, 1, 0), (13, 0, 1)])
def test_group_with_13_entries_is_left_out_and_counted(singers, n, found, large):
    for i in range(n):
        sung(singers, i + 1)
    export, paths = singers.open()
    with export:
        assert len(list(recordings.open_groups(export, paths, seed=1, limit=9))) == found
        assert recordings.numbers(export, paths)["too_large"] == large


def test_hidden_value_in_the_text_is_found():
    one = Raw("known", [{"title": "Ramona (Be.9999)"}, {"title": "Ramona"}], [[], []], [(0, 1)], hidden={0: ["BE 9999"]})
    assert leaks(one)
    one.hidden = {1: ["BE 9999"], 0: ["12"]}        # shown only where it may be, and too short to tell
    assert not leaks(one)


def test_no_hidden_value_in_the_text(singers, tmp_path):
    for i in range(1, 30, 2):
        singers.record(i, "dnb", ("odeon", f"O-{i}"), disc=i)
        singers.record(i + 1, "discogs", ("odeon", f"O-{i}"), disc=i)
        for m in (i, i + 1):        # every third title holds the matrix
            singers.mention(m, m, f"Ramona {i}" + (f" [Be {i}0000]" if i % 3 == 0 else ""), recording=i, matrix=f"Be {i}0000")
        singers.pairs.append((i, i + 1, "join", True, True))
    export, paths = singers.open()
    with export:
        report = draw(export, paths, tmp_path / "out", "test", ["discs"])
    keys = read_keys(tmp_path / "out" / "keys-test.jsonl")
    drawn = read_groups(tmp_path / "out" / "groups-test.jsonl")
    assert len(drawn) == 10 and report["discs"]["dropped"] == 5
    for group in drawn:
        for entry in group.entries:
            assert not [h for h in keys[group.id].hidden[entry.label] if h in json.dumps(entry.facts)]


def test_main_draw_excludes_the_test_groups(catalogue, tmp_path):
    for i in range(1, 60, 2):
        for m, source in ((i, "dnb"), (i + 1, "discogs")):
            catalogue.record(m, source, ("odeon", f"O-{i}"))
            catalogue.mention(m, m, f"Ramona {i}")
    export, paths = catalogue.open()
    out = tmp_path / "out"
    with export:
        draw(export, paths, out, "test", ["discs"])
        (out / "keys-trial.jsonl").write_text("")
        report = draw(export, paths, out, "main", ["discs"])
    test, main = (set(read_keys(out / f"keys-{s}.jsonl")) for s in ("test", "main"))
    assert len(test) == 10 and len(main) == 20 and not test & main
    assert report["discs"]["short"] == {"open": 480, "known": 160}


def test_answered_groups_are_not_drawn_again(catalogue, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "answers-claude-haiku-5-5.jsonl").write_text('{"id": "x", "stage": "test"}\n')
    export, paths = catalogue.open()
    with export, pytest.raises(SystemExit, match="answers"):
        draw(export, paths, out, "test", ["discs"])


def test_number_of_a_namesake_is_not_shown_on_known_persons(catalogue):
    """Discogs calls the second one "Franz Huber (2)": that is the answer."""
    catalogue.record(1, "discogs")
    for person, name in ((1, "Franz Huber"), (2, "Franz Huber (2)")):
        catalogue.person(person, "Franz Huber", gnd=f"11800000{person}")
        catalogue.mention(person, 1, f"Lied {person}", (name, "vocal", person), ("Otto Ott (3)", "instrumental", None))
    (one,) = groups(persons.known_groups, catalogue)
    assert "(2)" not in texts(one) and "(3)" not in texts(one)
    assert [e["names_as_credited"] for e in one.entries] == [["Franz Huber"]] * 2
    assert [e["titles"][0]["with"] for e in one.entries] == [["Otto Ott"]] * 2
    (opened,) = groups_again(persons.open_groups, catalogue)
    assert "Franz Huber (2)" in texts(opened)       # there it is evidence


@pytest.mark.parametrize("shared", ["nothing", "recording", "disc", "number", "label", "matrix"])
def test_open_works_that_a_rule_can_decide_are_left_out(catalogue, shared):
    c = catalogue
    for i in (1, 2):
        c.record(i, number=(None if shared == "label" else "odeon", "O-1" if shared in ("number", "label") else f"O-{i}"),
                 disc=9 if shared == "disc" else i, label=5)        # many labels belong to no family
        c.work(i, "Ramona", f"k{i}")
        c.mention(i, i, "Ramona", recording=7 if shared == "recording" else None, work=(i, "local"),
                  matrix=("Be 4711", "be-4711")[i - 1] if shared == "matrix" else f"{i}")
    export, paths = c.open()
    with export:
        found = list(works.open_groups(export, paths, seed=1, limit=5))
        counted = works.numbers(export, paths)
    assert len(found) == counted["open_groups"] == (shared == "nothing")
    assert counted["by_rule"] == (shared != "nothing")


def test_work_shows_number_and_matrix(catalogue):
    for i in (1, 2):
        catalogue.record(i, number=("odeon", f"O-{i}"))
        catalogue.work(i, "Ramona", f"k{i}")
        catalogue.mention(i, i, "Ramona", matrix=f"Be {i}", work=(i, "local"))
    (one,) = groups(works.open_groups, catalogue)
    assert [(e["labels_and_numbers"], e["matrices"]) for e in one.entries] == [(["Odeon O-1"], ["Be 1"]), (["Odeon O-2"], ["Be 2"])]


@pytest.mark.parametrize("shared", ["disc", "number"])
def test_known_work_shares_no_disc_or_number(hard_work, shared):
    """Entry 5 is the same work, but a rule would find it."""
    c = hard_work
    c.rows["issue"].append((1, None, "odeon", "O-1", False, "Odeon", "O-1"))
    c.record(5, "bnf", ("odeon", "O-1") if shared == "number" else None, disc=1 if shared == "disc" else None)
    c.mention(5, 5, "Drei alte Linden", ("Hans Winkler", "composer", None), recording=73, matrix="D 97", work=(10, "composer_exact"))
    (one,) = [g for g in groups(works.known_groups, c) if g.kind == HARD]
    assert [r for r in one.records] == [[("sbn", "1")], [("discogs", "3")], [("bnf", "4")]]


def test_known_work_without_another_entry_is_left_out(hard_work):
    """The only other entry of the right work is on the disc of the first one."""
    hard_work.rows["record"][2] = (3, "discogs", "3", 1)
    assert [g for g in groups(works.known_groups, hard_work) if g.kind == HARD] == []


def test_proof_matrix_elsewhere_drops_the_group(hard_work):
    (one,) = [g for g in groups(works.known_groups, hard_work) if g.kind == HARD]
    assert not leaks(one)
    one.entries[1]["matrices"] = ["ora-4711"]
    assert leaks(one)


def test_entry_linked_to_two_works_stands_in_no_known_group(hard_work):
    """It would be shown twice: an easy match, or one that no answer can get right."""
    c = hard_work
    c.work(13, "Drei alte Linden", "meier", origin="gnd")       # a second GND work of the same title and composer
    c.rows["mention_work"].append((4, 13, "composer_exact", "candidate"))
    c.record(6, "dnb")
    c.mention(6, 6, "Drei alte Linden", ("Max Meier", "composer", None), ("Hans Winkler", "composer", None), recording=74, matrix="E 96",
              work=(11, "composer_exact"))
    c.rows["mention_work"].append((6, 10, "composer_exact", "candidate"))
    (one,) = [g for g in groups(works.known_groups, c) if g.kind == HARD]
    assert [r for r in one.records] == [[("sbn", "1")], [("discogs", "3")], [("bnf", "4")]]


def test_proof_matrix_in_another_spelling_drops_the_group(hard_work):
    """W 82040 and 1-82040-B are one matrix."""
    hard_work.rows["mention"][2] = (3, 3, "Drei alte Linden", None, 71, "1-4711-B", True)
    (one,) = [g for g in groups(works.known_groups, hard_work) if g.kind == HARD]
    assert leaks(one)


def test_rival_on_the_same_disc_as_the_right_work_is_left_out(hard_work):
    """One recording under two works: a key that is wrong somewhere, and an invitation to join."""
    hard_work.rows["record"][3] = (4, "bnf", "4", 3)
    (one,) = [g for g in groups(works.known_groups, hard_work) if g.kind == HARD]
    assert [r for r in one.records] == [[("sbn", "1")], [("discogs", "3")]]

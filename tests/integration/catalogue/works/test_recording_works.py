# Entries of one recording or disc side move to one work (catalogue.works.recording_works, build step
# B5d, #365 and #381).

import pytest

from catalogue.web.queries.works import recording_works
from catalogue.works.recording_works import group_ids, unite_works
from tests.works_helpers import import_sides, mention_id, record

YOUMANS = [("Vincent Youmans", "Komponist")]


def entries(conn, *rows):
    """Confirmed entries (external id, title, credits) of one recording; -> their mention ids."""
    import_sides(conn, *[record(i, title, credits, matrix="xBo 1234") for i, title, credits in rows])
    ids = [mention_id(conn, i) for i, _, _ in rows]
    recording = conn.execute("select recording_id r from mention where id = %s", (ids[0],)).fetchone()["r"]
    assert recording is not None
    conn.execute("update mention set recording_id = %s, link_status = 'confirmed' where id = any(%s)", (recording, ids))
    return ids


def work(conn, title, composer=None):
    return conn.execute("insert into work (title, composer_key, origin, status, work_key)"
                        " values (%s, %s, 'local', 'candidate', %s) returning id",
                        (title, composer, f"{composer or '-'}|{title}")).fetchone()["id"]


def link(conn, mention, work_id, **fields):
    row = {"mention_id": mention, "work_id": work_id, "status": "candidate", "method": "local", "segment": "Carioca",
           "title_kind": "original", "side_uncertain": False, "build_version": "test"} | fields
    conn.execute(f"insert into mention_work ({', '.join(row)}) values ({', '.join(['%s'] * len(row))})",
                 tuple(row.values()))


def links(conn, mention):
    return {(r["work_id"], r["method"], r["status"]) for r in conn.execute(
        "select work_id, method, status from mention_work where mention_id = %s", (mention,))}


def redirects(conn):
    return {r["old_id"]: r["new_id"] for r in conn.execute("select old_id, new_id from work_redirect")}


@pytest.fixture
def carioca(catalogue_db):
    """Entry a without composer on its own local work, entry b on the work by Youmans."""
    conn = catalogue_db
    a, b = entries(conn, ("a", "Carioca", []), ("b", "Carioca", YOUMANS))
    old, target = work(conn, "Carioca"), work(conn, "Carioca", "youmans")
    link(conn, a, old)
    link(conn, b, target)
    return conn, a, b, old, target


def test_the_link_moves_and_the_old_one_is_rejected(carioca):
    conn, a, b, old, target = carioca
    counts = unite_works(conn)
    assert links(conn, a) == {(old, "local", "rejected"), (target, "recording", "candidate")}
    assert links(conn, b) == {(target, "local", "candidate")}
    new = conn.execute("select * from mention_work where method = 'recording'").fetchone()
    assert (float(new["confidence"]), new["segment"], new["title_kind"]) == (0.5, "Carioca", "original")
    assert {k: counts[k] for k in ("groups", "moves", "title", "comparable", "split_before", "split_after",
                                   "emptied", "changed")} == {
        "groups": 1, "moves": 1, "title": 1, "comparable": 1, "split_before": 1, "split_after": 0,
        "emptied": 1, "changed": 1}


def test_an_emptied_local_work_redirects_to_where_most_entries_went(catalogue_db):
    conn = catalogue_db
    ids = entries(conn, *[(x, "Carioca", []) for x in "abc"], *[(x, "Carioca", YOUMANS) for x in "def"])
    # three recordings: the emptied work's entries go to one work once and to another twice
    recordings = [conn.execute("insert into recording (matrix_key, family, prefix, number, suffix)"
                               " values (%s, 'test', '', %s, '') returning id", (f"test||{n}|", str(n))).fetchone()["id"]
                  for n in range(3)]
    old, few, most = work(conn, "Carioca"), work(conn, "Carioca", "youmans"), work(conn, "The Carioca", "youmans")
    for n, (x, y, target) in enumerate(zip(ids[:3], ids[3:], (few, most, most))):
        conn.execute("update mention set recording_id = %s where id = any(%s)", (recordings[n], [x, y]))
        link(conn, x, old)
        link(conn, y, target)
    assert unite_works(conn)["emptied"] == 1
    assert redirects(conn) == {old: most}
    assert conn.execute("select count(*) n from work where id = %s", (old,)).fetchone()["n"] == 1


def test_a_work_with_entries_elsewhere_stays(carioca):
    conn, a, _, old, target = carioca
    # another record of the same source on no recording keeps the old work
    c = conn.execute("insert into mention (source_record_id, title, normalizer_version)"
                     " select source_record_id, 'Carioca', normalizer_version from mention"
                     " where id = %s returning id", (a,)).fetchone()["id"]
    link(conn, c, old)
    counts = unite_works(conn)
    assert counts["moves"] == 1 and counts["emptied"] == 0 and redirects(conn) == {}
    assert links(conn, c) == {(old, "local", "candidate")}


def test_a_second_run_changes_nothing(carioca):
    conn, a, _, old, target = carioca
    first = unite_works(conn)
    before = links(conn, a), redirects(conn)
    second = unite_works(conn)
    assert second["moves"] == first["moves"] == 1 and second["changed"] == 0
    assert (links(conn, a), redirects(conn)) == before


def test_a_move_is_undone_when_its_evidence_is_gone(carioca):
    conn, a, b, old, target = carioca
    unite_works(conn)
    conn.execute("delete from mention_work where mention_id = %s", (b,))
    counts = unite_works(conn)
    assert counts["moves"] == 0 and counts["changed"] == 1
    assert links(conn, a) == {(old, "local", "candidate")} and redirects(conn) == {}


def test_a_rejected_work_is_no_target(carioca):
    conn, a, _, old, target = carioca
    link(conn, a, target, status="rejected")
    assert unite_works(conn)["moves"] == 0
    assert links(conn, a) == {(old, "local", "candidate"), (target, "local", "rejected")}


def test_a_hand_decision_survives_the_move_and_its_undoing(carioca):
    conn, a, b, old, target = carioca
    by_hand = work(conn, "Flying down to Rio")
    link(conn, a, by_hand, status="rejected", segment="Rio")
    unite_works(conn)
    assert unite_works(conn)["changed"] == 0
    conn.execute("delete from mention_work where mention_id = %s", (b,))
    unite_works(conn)
    assert links(conn, a) == {(old, "local", "candidate"), (by_hand, "local", "rejected")}


@pytest.mark.parametrize("case", ["candidate", "both sides", "side_uncertain", "contained_in", "two works"])
def test_left_out_entries(carioca, case):
    conn, a, _, old, _ = carioca
    if case == "candidate":
        conn.execute("update mention set link_status = 'candidate' where id = %s", (a,))
    elif case == "both sides":
        conn.execute("update mention set title = 'Carioca / Orchids' where id = %s", (a,))
    elif case == "side_uncertain":
        conn.execute("update mention_work set side_uncertain = true where mention_id = %s", (a,))
    elif case == "contained_in":
        conn.execute("update mention_work set title_kind = 'contained_in' where mention_id = %s", (a,))
    else:
        link(conn, a, work(conn, "Orchids in the moonlight"))
    assert unite_works(conn)["moves"] == 0


def test_a_part_wins_over_its_whole(gnd_loaded):
    conn = gnd_loaded
    puccini = [("Puccini, Giacomo", "Komponist")]
    aria, opera = [conn.execute("select id from work where title = %s", (t,)).fetchone()["id"]
                   for t in ("O mio babbino caro", "Gianni Schicchi")]
    a, b = entries(conn, ("a", "Gianni Schicchi: O mio babbino caro", puccini),
                   ("b", "Gianni Schicchi - O mio babbino caro", puccini))
    link(conn, a, opera, method="composer_exact", confidence=0.9)
    link(conn, b, aria, method="parent_part", confidence=0.9)
    unite_works(conn)
    assert (aria, "recording", "candidate") in links(conn, a)
    assert opera not in redirects(conn)


def test_dry_run_writes_nothing(carioca):
    conn, a, _, old, target = carioca
    counts = unite_works(conn, commit=False, write=False)
    assert counts["moves"] == counts["changed"] == counts["emptied"] == 1
    assert links(conn, a) == {(old, "local", "candidate")} and redirects(conn) == {}
    assert [(r["mention_id"], r["from_work"], r["to_work"], r["how"]) for r in conn.execute(
        "select * from _rw_move")] == [(a, old, target, "title")]


def test_a_scope_limits_a_dry_run_and_cannot_be_written(carioca):
    conn, a, *_ = carioca
    recording = conn.execute("select recording_id r from mention where id = %s", (a,)).fetchone()["r"]
    with pytest.raises(ValueError):
        unite_works(conn, {recording})
    assert unite_works(conn, {recording + 1}, commit=False, write=False)["moves"] == 0


# --- the dry run ---

@pytest.fixture
def cli(catalogue_db_url, monkeypatch):
    from catalogue.works import recording_works
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", catalogue_db_url)
    return recording_works.main


def test_dry_run_command_leaves_the_database_unchanged(carioca, cli, capsys):
    conn, a, _, old, _ = carioca
    conn.commit()
    assert cli(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "moves 1" in out and "split_before 1" in out and "split_after 0" in out
    assert links(conn, a) == {(old, "local", "candidate")}


def test_without_dry_run_the_command_refuses(cli, capsys):
    assert cli([]) == 2
    assert "B5d" in capsys.readouterr().err


def test_the_sample_limits_the_dry_run(carioca, cli, capsys):
    conn, *_ = carioca
    conn.commit()
    assert cli(["--dry-run", "--sample", "0"]) == 0
    assert "groups 0" in capsys.readouterr().out


def test_review_writes_a_repeatable_sample(carioca, cli, tmp_path):
    import csv
    conn, a, _, old, target = carioca
    conn.commit()
    files = [tmp_path / "a.csv", tmp_path / "b.csv"]
    for file in files:
        assert cli(["--dry-run", "--review", str(file)]) == 0
    assert files[0].read_bytes() == files[1].read_bytes()
    with open(files[0], encoding="utf-8", newline="") as f:
        [row] = csv.DictReader(f)
    assert list(row) == ["random", "how", "recording_id", "source", "external_id", "mention_id", "title", "credits",
                         "from_work", "from_title", "from_composer", "to_work", "to_title", "to_composer",
                         "evidence_source", "evidence_external_id", "evidence_title"]
    assert (row["random"], row["how"], row["external_id"], row["mention_id"], row["from_work"], row["to_work"],
            row["to_composer"], row["evidence_external_id"]) == (
        "1", "title", "a", str(a), str(old), str(target), "youmans", "b")


def test_review_adds_rows_of_the_rare_kinds(catalogue_db):
    """REVIEW_ROWS random moves, then more until every kind has REVIEW_PER_KIND."""
    from catalogue.works.recording_works import pick_review
    conn = catalogue_db
    conn.execute("create temp table _rw_move (mention_id bigint, from_work bigint, to_work bigint, how text,"
                 " evidence_mention bigint)")
    conn.execute("insert into _rw_move select n, 1, 2, case when n <= 45 then 'numbers' else 'title' end, 3"
                 " from generate_series(1, 3000) n")
    picked = pick_review(conn, seed=365)
    first = [m for m, random in picked if random]
    assert len(first) == 100 and len({m for m, _ in picked}) == len(picked)
    assert sum(m <= 45 for m, _ in picked) == 40
    assert all(m <= 45 for m, random in picked if not random)
    assert pick_review(conn, seed=365) == picked != pick_review(conn, seed=1)


def test_a_move_to_a_weakly_linked_work_stays_marked_as_weak(gnd_loaded):
    conn = gnd_loaded
    a, b, c = entries(conn, ("a", "Carioca", []), ("b", "Carioca", YOUMANS), ("c", "Carioca", YOUMANS))
    old = work(conn, "Carioca")
    target = conn.execute("select id from work where origin <> 'local' order by id limit 1").fetchone()["id"]
    conn.execute("update work set composer_key = 'youmans' where id = %s", (target,))
    link(conn, a, old)
    link(conn, b, target, method="parent_only")
    unite_works(conn)
    recording = conn.execute("select recording_id r from mention where id = %s", (a,)).fetchone()["r"]
    assert links(conn, a) == {(old, "local", "rejected"), (target, "recording_weak", "candidate")}
    assert [x.weak for x in recording_works(conn, recording)[0]] == [True]
    assert unite_works(conn)["changed"] == 0
    # a proper match turns the moved link into a strong one, and the link before the move stays known
    link(conn, c, target, method="composer_exact")
    unite_works(conn)
    assert links(conn, a) == {(old, "local", "rejected"), (target, "recording", "candidate")}
    conn.execute("delete from mention_work where mention_id = any(%s)", ([b, c],))
    unite_works(conn)
    assert links(conn, a) == {(old, "local", "candidate")}


# --- entries on one side of a joined disc (#381) ---

def side(conn, *mentions, how="title"):
    for mention in mentions:
        conn.execute("insert into mention_disc_side values (%s, %s, %s)", (mention, min(mentions), how))


def bare(conn, external_id, title="Carioca", credits=()):
    """An entry without a recording; -> its mention id."""
    import_sides(conn, record(external_id, title, credits))
    mention = mention_id(conn, external_id)
    assert conn.execute("select recording_id r from mention where id = %s", (mention,)).fetchone()["r"] is None
    return mention


@pytest.fixture
def copies(catalogue_db):
    """Entry a without recording and composer on its own local work, entry b, on the same side, on Youmans's."""
    conn = catalogue_db
    [b] = entries(conn, ("b", "Carioca", YOUMANS))
    a = bare(conn, "a")
    old, target = work(conn, "Carioca"), work(conn, "Carioca", "youmans")
    link(conn, a, old)
    link(conn, b, target)
    side(conn, a, b)
    return conn, a, b, old, target


def test_an_entry_without_a_recording_moves_to_the_work_of_its_copy(copies):
    conn, a, b, old, target = copies
    counts = unite_works(conn)
    assert links(conn, a) == {(old, "local", "rejected"), (target, "disc_side", "candidate")}
    assert links(conn, b) == {(target, "local", "candidate")}
    assert (counts["groups"], counts["moves"], counts["by_side"]) == (1, 1, 1)


def test_evidence_on_the_recording_keeps_the_method_recording(carioca):
    conn, a, b, old, target = carioca
    side(conn, a, b, how="matrix")
    assert unite_works(conn)["by_side"] == 0
    assert (target, "recording", "candidate") in links(conn, a)


def test_weak_target_over_a_side(gnd_loaded):
    conn = gnd_loaded
    a, b, c = bare(conn, "a"), bare(conn, "b"), bare(conn, "c")
    target = conn.execute("select id from work where origin <> 'local' order by id limit 1").fetchone()["id"]
    conn.execute("update work set composer_key = 'youmans' where id = %s", (target,))
    link(conn, a, work(conn, "Carioca"))
    link(conn, b, target, method="parent_only")
    side(conn, a, b)
    unite_works(conn)
    assert (target, "disc_side_weak", "candidate") in links(conn, a)
    assert unite_works(conn)["changed"] == 0
    # a proper match on the side turns the moved link into a strong one
    link(conn, c, target, method="composer_exact")
    conn.execute("insert into mention_disc_side values (%s, %s, 'title')", (c, a))
    unite_works(conn)
    assert (target, "disc_side", "candidate") in links(conn, a)


def test_recording_and_side_connect_a_group(catalogue_db):
    conn = catalogue_db
    a, b = entries(conn, ("a", "Carioca", YOUMANS), ("b", "Carioca", []))
    c = bare(conn, "c")
    target = work(conn, "Carioca", "youmans")
    link(conn, a, target)
    link(conn, b, work(conn, "Carioca"))
    link(conn, c, work(conn, "Carioca (Foxtrot)"))
    side(conn, b, c)
    counts = unite_works(conn)
    assert (counts["groups"], counts["moves"], counts["by_side"]) == (1, 2, 1)
    assert (target, "recording", "candidate") in links(conn, b)
    assert (target, "disc_side", "candidate") in links(conn, c)


def test_contradicting_composers_stay_over_a_side(catalogue_db):
    conn = catalogue_db
    a, b = bare(conn, "a", credits=[("Franz Lehár", "Komponist")]), bare(conn, "b", credits=YOUMANS)
    link(conn, a, work(conn, "Carioca", "lehar"))
    link(conn, b, work(conn, "Carioca", "youmans"))
    side(conn, a, b)
    counts = unite_works(conn)
    assert (counts["moves"], counts["held_composer"]) == (0, 2)       # each of the two is held


def test_unconfirmed_recording_connects_nothing(catalogue_db):
    conn = catalogue_db
    x, z = entries(conn, ("x", "Carioca", []), ("z", "Carioca", []))
    y = bare(conn, "y", credits=YOUMANS)     # the import links x again, so its status is set after it
    conn.execute("update mention set link_status = 'candidate' where id = %s", (x,))
    target = work(conn, "Carioca", "youmans")
    own, stays = work(conn, "Carioca"), work(conn, "Carioca (z)")
    link(conn, x, own)
    link(conn, y, target)
    link(conn, z, stays)
    side(conn, x, y)
    assert conn.execute("select link_status s from mention where id = %s", (x,)).fetchone()["s"] == "candidate"
    unite_works(conn)
    assert links(conn, x) == {(own, "local", "rejected"), (target, "disc_side", "candidate")}
    assert links(conn, z) == {(stays, "local", "candidate")}


def test_title_of_both_sides_stays(copies):
    conn, a, *_ = copies
    conn.execute("update mention set title = 'Carioca / Orchids' where id = %s", (a,))
    assert unite_works(conn)["moves"] == 0


def test_a_second_run_with_sides_changes_nothing(copies):
    conn, a, *_ = copies
    unite_works(conn)
    before = links(conn, a), redirects(conn)
    assert unite_works(conn)["changed"] == 0
    assert (links(conn, a), redirects(conn)) == before


def test_moves_are_undone_when_the_side_is_gone(copies):
    conn, a, _, old, target = copies
    unite_works(conn)
    assert redirects(conn) == {old: target}
    conn.execute("delete from mention_disc_side")
    assert unite_works(conn)["changed"] == 1
    assert links(conn, a) == {(old, "local", "candidate")} and redirects(conn) == {}


def test_a_scope_reaches_the_whole_group(catalogue_db):
    conn = catalogue_db
    a, b = entries(conn, ("a", "Carioca", YOUMANS), ("b", "Carioca", []))
    c = bare(conn, "c")
    link(conn, a, work(conn, "Carioca", "youmans"))
    for mention, title in ((b, "Carioca"), (c, "Carioca (c)")):
        link(conn, mention, work(conn, title))
    side(conn, b, c)
    recording = conn.execute("select recording_id r from mention where id = %s", (a,)).fetchone()["r"]
    assert unite_works(conn, {recording}, commit=False, write=False)["moves"] == 2
    assert unite_works(conn, {recording + 1}, commit=False, write=False)["moves"] == 0


def test_recordings_and_sides_are_numbered_apart():
    # recording 7 and side 7 are different things; recording 1 connects the sides 7 and 8
    groups = group_ids([(1, 7), (1, 8), (7, 9)])
    assert groups[-1] == groups[7] == groups[8]
    assert groups[-7] == groups[9] != groups[7]


def test_the_dry_run_works_before_the_sides_are_stored(copies, cli, capsys):
    """A build from before #381 has no table mention_disc_side: the dry run derives the sides itself."""
    conn, a, b, old, _ = copies
    conn.execute("update source_record set disc_id = (select min(disc_id) from source_record)")
    conn.execute("alter table mention_disc_side rename to mention_disc_side_away")
    conn.commit()
    try:
        assert cli(["--dry-run"]) == 0
        assert "by_side 1" in capsys.readouterr().out
        assert links(conn, a) == {(old, "local", "candidate")}
    finally:
        conn.rollback()
        conn.execute("alter table mention_disc_side_away rename to mention_disc_side")
        conn.commit()

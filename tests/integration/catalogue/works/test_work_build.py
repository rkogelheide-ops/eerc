# The build pass: stored sides -> mention_work, local works, mention_no_work (catalogue.works.build).

import pytest

from catalogue.importers import discogs
from catalogue.importers.flow import run_import
from catalogue.importers.model import SourceRecord
from catalogue.rederive_sides import rederive_sides
from catalogue.works import anchors, build, clustering
from tests.works_helpers import gnd_work, import_sides, mention_id, record, write_snapshot

PUCCINI = [("Puccini, Giacomo", "Komponist")]
GRUN = [("Bernhard Grün", "Komponist")]


def links(conn, mid):
    return {(r["work_id"], r["status"], r["method"]) for r in conn.execute(
        "select work_id, status, method from mention_work where mention_id = %s", (mid,))}


def test_build_links_fixture_side_to_gnd_work(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "O mein teures Väterchen", PUCCINI))
    stats = build.build_works(conn)
    row = conn.execute("select * from mention_work where mention_id = %s", (mention_id(conn, "a"),)).fetchone()
    assert (row["work_id"], row["status"], row["method"]) == (gnd_work(conn, "300122241"), "candidate", "composer_exact")
    assert row["build_version"] == build.BUILD_VERSION and row["segment"] == "O mein teures Väterchen"
    assert stats.linked == 1 and stats.mentions == 1


def test_both_sides_title_links_both_works_uncertain(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "Vissi D'arte / O Mio Babbino Caro", PUCCINI))
    build.build_works(conn)
    rows = conn.execute("select work_id, side_uncertain from mention_work where mention_id = %s",
                        (mention_id(conn, "a"),)).fetchall()
    assert {(r["work_id"], r["side_uncertain"]) for r in rows} == {
        (gnd_work(conn, "300122535"), True), (gnd_work(conn, "300122241"), True)}


def test_build_is_idempotent(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "O mio babbino caro", PUCCINI), record("b", "Mein kleiner grüner Kaktus", GRUN),
                 record("c", "Rezitation: Der Erlkönig"))
    first = build.build_works(conn)
    works = conn.execute("select count(*) n from work").fetchone()["n"]
    again = build.build_works(conn)
    assert first.rows_written > 0 and first.local_works_created == 1 and first.no_work == 1
    assert again.rows_written == 0 and again.skipped_unchanged == again.mentions == 3
    assert conn.execute("select count(*) n from work").fetchone()["n"] == works


def test_changed_credit_rebuilds_only_that_mention(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "O mio babbino caro", [("Verdi, Giuseppe", "Komponist")]),
                 record("b", "Vissi d'arte", PUCCINI))
    build.build_works(conn)
    # Verdi has no "O mio babbino caro": a local candidate work (composer known), no GND link.
    assert {m for _, _, m in links(conn, mention_id(conn, "a"))} == {"local"}
    conn.execute("update mention_person set name_as_credited = 'Puccini, Giacomo' where mention_id = %s",
                 (mention_id(conn, "a"),))
    conn.commit()
    stats = build.build_works(conn)
    assert stats.skipped_unchanged == 1 and stats.linked == 1
    assert links(conn, mention_id(conn, "a")) == {(gnd_work(conn, "300122241"), "candidate", "composer_exact")}


def test_decision_rejected_suppresses_link(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "O mio babbino caro", PUCCINI))
    build.build_works(conn)
    mid, babbino = mention_id(conn, "a"), gnd_work(conn, "300122241")
    build.record_work_decision(conn, mid, babbino, "rejected", "test")
    assert links(conn, mid) == set()
    conn.execute("delete from mention_work_state")     # force a full rebuild
    conn.commit()
    build.build_works(conn)
    assert links(conn, mid) == set()


def test_decision_confirmed_is_kept_and_marked(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "Lauretta singt", PUCCINI))
    build.build_works(conn)
    mid, babbino = mention_id(conn, "a"), gnd_work(conn, "300122241")
    build.record_work_decision(conn, mid, babbino, "confirmed", "test", reason="known recording")
    conn.execute("delete from mention_work_state")
    conn.commit()
    build.build_works(conn)
    assert (babbino, "confirmed", "decision") in links(conn, mid)


def test_rebuild_after_reimport_keeps_decision(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "Lauretta singt", PUCCINI))
    build.build_works(conn)
    babbino = gnd_work(conn, "300122241")
    build.record_work_decision(conn, mention_id(conn, "a"), babbino, "confirmed", "test")
    import_sides(conn, record("a", "Lauretta singt (1928)", PUCCINI))     # changed payload: mention recreated
    new_mid = mention_id(conn, "a")
    assert links(conn, new_mid) == set()
    build.build_works(conn)
    assert (babbino, "confirmed", "decision") in links(conn, new_mid)


def test_local_work_key_stable_across_rebuilds(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "Mein kleiner grüner Kaktus", GRUN), record("b", "Mein kleiner grüner Kaktus", GRUN))
    build.build_works(conn)
    work = conn.execute("select * from work where origin = 'local'").fetchone()
    assert (work["work_key"], work["status"], work["composer_key"]) == ("grun|mein kleiner gruner kaktus", "candidate", "grun")
    assert links(conn, mention_id(conn, "a")) == {(work["id"], "candidate", "local")}
    conn.execute("delete from mention_work_state")
    conn.commit()
    build.build_works(conn)
    assert [r["id"] for r in conn.execute("select id from work where origin = 'local'")] == [work["id"]]
    assert links(conn, mention_id(conn, "a")) == {(work["id"], "candidate", "local")}   # still a local link


def test_second_side_later_creates_local_work_for_both(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "Ein Lied ohne Namen am Rhein"))
    assert build.build_works(conn).local_works_created == 0
    import_sides(conn, record("b", "Ein Lied ohne Namen am Rhein"))
    stats = build.build_works(conn)
    assert stats.local_works_created == 1 and stats.skipped_unchanged == 1
    work = conn.execute("select id from work where origin = 'local'").fetchone()["id"]
    assert links(conn, mention_id(conn, "a")) == links(conn, mention_id(conn, "b")) == {(work, "candidate", "local")}


def test_non_musical_side_gets_no_work(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "Rezitation: Der Erlkönig"))
    build.build_works(conn)
    row = conn.execute("select * from mention_no_work where mention_id = %s", (mention_id(conn, "a"),)).fetchone()
    assert row["reason"] == "non_musical"


def test_merge_writes_redirect(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "Vesti la giubba", [("Leoncavallo, Ruggiero", "Komponist")]))
    build.build_works(conn)
    keep, drop = gnd_work(conn, "1290802076"), gnd_work(conn, "7657679-6")
    assert {w for w, _, _ in links(conn, mention_id(conn, "a"))} == {keep, drop}   # both GND records
    build.merge_works(conn, keep, drop)
    assert {w for w, _, _ in links(conn, mention_id(conn, "a"))} == {keep}
    assert conn.execute("select new_id from work_redirect where old_id = %s", (drop,)).fetchone()["new_id"] == keep


def kaktus_with_gnd_title(conn):
    """Give a GND work Grün's composer key and the title "Mein kleiner grüner Kaktus" (a quarterly reload)."""
    work = gnd_work(conn, "300122233")
    conn.execute("update work set composer_key = 'grun', updated_at = now() where id = %s", (work,))
    conn.execute("insert into work_title (work_id, title, normalized, kind, source)"
                 " values (%s, 'Mein kleiner grüner Kaktus', 'mein kleiner gruner kaktus', 'variant', 'gnd')", (work,))
    conn.commit()
    return work


def test_local_work_does_not_hide_a_later_gnd_work(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "Mein kleiner grüner Kaktus", GRUN), record("b", "Mein kleiner grüner Kaktus", GRUN))
    build.build_works(conn)
    gnd = kaktus_with_gnd_title(conn)
    build.build_works(conn)
    assert links(conn, mention_id(conn, "a")) == {(gnd, "candidate", "composer_exact")}


def test_local_work_emptied_by_an_anchor_redirects_to_it(gnd_loaded):
    # Issue #105: a local duplicate whose sides all moved to one anchor work keeps its public id
    # as a redirect to that work.
    conn = gnd_loaded
    import_sides(conn, record("a", "Mein kleiner grüner Kaktus", GRUN), record("b", "Mein kleiner grüner Kaktus", GRUN))
    build.build_works(conn)
    local = conn.execute("select id from work where origin = 'local'").fetchone()["id"]
    gnd = kaktus_with_gnd_title(conn)
    stats = build.build_works(conn)
    assert stats.local_works_redirected == 1
    assert conn.execute("select new_id from work_redirect where old_id = %s", (local,)).fetchone()["new_id"] == gnd
    again = build.build_works(conn)
    assert again.rows_written == 0 and again.local_works_redirected == 0


def test_local_work_split_over_two_anchors_gets_no_redirect(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "Mein kleiner grüner Kaktus", GRUN), record("b", "Mein kleiner grüner Kaktus", GRUN))
    build.build_works(conn)
    local = conn.execute("select id from work where origin = 'local'").fetchone()["id"]
    kaktus_with_gnd_title(conn)
    other = gnd_work(conn, "300122241")
    conn.execute("update work set composer_key = 'grun', updated_at = now() where id = %s", (other,))
    conn.execute("insert into work_title (work_id, title, normalized, kind, source)"
                 " values (%s, 'Mein kleiner grüner Kaktus', 'mein kleiner gruner kaktus', 'variant', 'gnd')", (other,))
    conn.commit()
    build.build_works(conn)
    assert conn.execute("select 1 from work_redirect where old_id = %s", (local,)).fetchone() is None


def test_merged_local_work_stays_merged_after_rebuild(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "Mein kleiner grüner Kaktus", GRUN), record("b", "Mein kleiner grüner Kaktus", GRUN))
    build.build_works(conn)
    local = conn.execute("select id from work where origin = 'local'").fetchone()["id"]
    keep = gnd_work(conn, "300122233")
    build.merge_works(conn, keep, local)
    conn.execute("delete from mention_work_state")      # every side again, as after a GND reload
    conn.commit()
    stats = build.build_works(conn)
    assert stats.local_works_created == 0
    assert links(conn, mention_id(conn, "a")) == {(keep, "candidate", "local")}
    again = build.build_works(conn)
    assert again.rows_written == 0


def test_merged_gnd_work_stays_merged_after_reload(gnd_loaded, tmp_path):
    conn = gnd_loaded
    import_sides(conn, record("a", "Vesti la giubba", [("Leoncavallo, Ruggiero", "Komponist")]))
    build.build_works(conn)
    keep, drop = gnd_work(conn, "1290802076"), gnd_work(conn, "7657679-6")
    build.merge_works(conn, keep, drop)
    stats = anchors.run(conn, write_snapshot(tmp_path / "again"))
    assert (stats.works_written, stats.titles_written, stats.relations_written) == (0, 0, 0)
    assert gnd_work(conn, "7657679-6") == drop          # no second row for the merged GND record
    conn.execute("delete from mention_work_state")
    conn.commit()
    build.build_works(conn)
    assert {w for w, _, _ in links(conn, mention_id(conn, "a"))} == {keep}


def test_dry_run_holds_the_pipeline_lock(gnd_loaded):
    from catalogue.db import pipeline_lock
    with pipeline_lock(gnd_loaded), pytest.raises(RuntimeError, match="another pipeline run"):
        build.main(["--dry-run"])


def test_dry_run_writes_nothing(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "O mio babbino caro", PUCCINI), record("b", "Mein kleiner grüner Kaktus", GRUN))
    stats = build.build_works(conn, dry_run=True)
    assert stats.linked == 1 and stats.local_works_created == 1
    for table in ("mention_work", "mention_work_state", "mention_no_work"):
        assert conn.execute(f"select count(*) n from {table}").fetchone()["n"] == 0
    assert conn.execute("select count(*) n from work where origin = 'local'").fetchone()["n"] == 0


def test_build_limited_to_mention_ids(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "O mio babbino caro", PUCCINI), record("b", "Vissi d'arte", PUCCINI))
    stats = build.build_works(conn, mention_ids=[mention_id(conn, "a")])
    assert stats.mentions == 1 and links(conn, mention_id(conn, "b")) == set()


def test_build_records_maintenance_run(gnd_loaded):
    conn = gnd_loaded
    import_sides(conn, record("a", "O mio babbino caro", PUCCINI))
    build.build_works(conn)
    run = conn.execute("select * from import_run where source_id is null order by id desc limit 1").fetchone()
    assert run["status"] == "done" and "build-works" in run["note"]


def test_sides_of_one_key_in_different_batches_form_one_local_work(gnd_loaded, monkeypatch):
    conn = gnd_loaded
    monkeypatch.setattr(build, "BATCH", 1)
    import_sides(conn, record("a", "Ein Lied ohne Namen am Rhein"), record("b", "Ein Lied ohne Namen am Rhein"))
    stats = build.build_works(conn)
    assert stats.local_works_created == 1
    work = conn.execute("select id from work where origin = 'local'").fetchone()["id"]
    assert links(conn, mention_id(conn, "a")) == links(conn, mention_id(conn, "b")) == {(work, "candidate", "local")}


def test_rebuild_with_new_index_version_keeps_local_works_untouched(gnd_loaded):
    # A changed anchor index re-matches every side; keys that did not change are not re-clustered.
    conn = gnd_loaded
    import_sides(conn, record("a", "Mein kleiner grüner Kaktus", GRUN), record("b", "Mein kleiner grüner Kaktus", GRUN))
    build.build_works(conn)
    local = conn.execute("select id from work where origin = 'local'").fetchone()["id"]
    conn.execute("update work set updated_at = now() where gnd = '300122241'")
    conn.commit()
    stats = build.build_works(conn)
    assert stats.skipped_unchanged == 0 and stats.rows_written == 0
    assert links(conn, mention_id(conn, "a")) == {(local, "candidate", "local")}


def test_side_without_composer_links_by_credited_person(gnd_loaded):
    # #121: Leoncavallo at the piano, credited as accompanist only, on his own "Mattinata".
    conn = gnd_loaded
    composer = conn.execute("insert into person (name) values ('Puccini, Giacomo') returning id").fetchone()["id"]
    merged = conn.execute("insert into person (name) values ('G. Puccini') returning id").fetchone()["id"]
    conn.execute("insert into person_redirect (old_id, new_id) values (%s, %s)", (merged, composer))
    work = gnd_work(conn, "300122241")
    conn.execute("update work set composer_person_id = %s, updated_at = now() where id = %s", (composer, work))
    import_sides(conn, record("a", "O mio babbino caro", [("Giacomo Puccini", "Begleitung")]))
    mid = mention_id(conn, "a")
    conn.execute("update mention_person set person_id = %s where mention_id = %s", (merged, mid))
    conn.commit()
    assert conn.execute("select role_category from mention_person where mention_id = %s",
                        (mid,)).fetchone()["role_category"] not in ("composer", "author", "lyricist", "arranger")
    build.build_works(conn)
    assert links(conn, mid) == {(work, "candidate", "composer_person")}


def test_title_made_generic_dissolves_its_composerless_local_work(gnd_loaded, monkeypatch):
    # #121: an existing composer-less local work of a title that becomes generic loses its sides.
    conn = gnd_loaded
    import_sides(conn, record("a", "Morgenlied ohne Namen"), record("b", "Morgenlied ohne Namen"))
    build.build_works(conn)
    assert {m for _, _, m in links(conn, mention_id(conn, "a"))} == {"local"}
    monkeypatch.setattr(clustering, "GENERIC_TITLES", clustering.GENERIC_TITLES | {"morgenlied ohne namen"})
    monkeypatch.setattr(build, "BUILD_VERSION", "works-test")
    build.build_works(conn)
    assert links(conn, mention_id(conn, "a")) == links(conn, mention_id(conn, "b")) == set()


def test_only_generic_keys_with_a_local_work_are_reclustered(gnd_loaded):
    # Review #3: a full run must not re-cluster every generic key in every batch.
    conn = gnd_loaded
    import_sides(conn, record("a", "Morgenlied ohne Namen"), record("b", "Morgenlied ohne Namen"))
    build.build_works(conn)
    keys = ["-|morgenlied ohne namen", "-|potpourri"]
    assert build.formed_local_keys(conn, keys) == {"-|morgenlied ohne namen"}


# work_recheck (#77): rederive-sides deletes a Discogs record's mentions and their work links; build-works
# re-clusters the noted keys and redirects the noted local works.

def _release(rid, *tracks):
    """A Discogs release without matrix values; tracks are (position, title, composer or None)."""
    return SourceRecord(str(rid), {
        "id": rid, "title": " / ".join(t for _, t, _ in tracks), "labels": [], "artists": [], "extraartists": [],
        "released": None, "identifiers": [], "formats": [{"qty": "1"}],
        "tracks": [{"position": pos, "title": title,
                    "extraartists": [{"name": composer, "role": "Composed By"}] if composer else []}
                   for pos, title, composer in tracks]})


def _import_old_way(conn, release, title):
    """Import the release, then store it as the code before #77 did: one mention without side
    with the release title and a release credit."""
    run_import(conn, discogs, [release], complete=False)
    rid = conn.execute("select id from source_record where external_id = %s", (release.external_id,)).fetchone()["id"]
    conn.execute("delete from mention where source_record_id = %s", (rid,))
    mid = conn.execute("insert into mention (source_record_id, matrix_raw, side, title, normalizer_version)"
                       " values (%s, '', null, %s, 'old') returning id", (rid, title)).fetchone()["id"]
    conn.execute("insert into mention_person (mention_id, position, name_as_credited, role)"
                 " values (%s, 0, 'Release Credit', 'Vocals')", (mid,))
    conn.commit()


def _side_ids(conn, external_id):
    return [r["id"] for r in conn.execute(
        "select m.id from mention m join source_record r on r.id = m.source_record_id"
        " where r.external_id = %s order by m.side", (external_id,))]


def _rewritten(conn, side_b):
    """R1 stored the old way ("Mio babbino caro", no composer) shares local work L with a side of R2;
    rederive-sides splits R1 into side A (Puccini's O mio babbino caro) and side_b. Returns L."""
    _import_old_way(conn, _release(900001, ("A", "Mio babbino caro", "Giacomo Puccini"), side_b),
                    "Mio babbino caro")
    run_import(conn, discogs, [_release(900002, ("A", "Mio babbino caro", None), ("B", "Andere Seite", None))],
               complete=False)
    build.build_works(conn)
    [local] = [r["id"] for r in conn.execute("select id from work where origin = 'local'")]
    assert rederive_sides(conn).records_rewritten == 1
    assert conn.execute("select count(*) n from work_recheck").fetchone()["n"] == 1
    return local


def test_recheck_redirects_work_to_single_successor(gnd_loaded):
    conn = gnd_loaded
    local = _rewritten(conn, ("B", "Mio babbino caro", "Giacomo Puccini"))
    stats = build.build_works(conn)
    babbino = gnd_work(conn, "300122241")
    assert {w for m in _side_ids(conn, "900001") for w, _, _ in links(conn, m)} == {babbino}
    assert conn.execute("select new_id from work_redirect where old_id = %s", (local,)).fetchone()["new_id"] == babbino
    assert stats.local_works_redirected == 1 and stats.emptied_without_successor == 0
    assert links(conn, _side_ids(conn, "900002")[0]) == set()   # the key lost its second side
    assert conn.execute("select count(*) n from work_recheck").fetchone()["n"] == 0


def test_recheck_redirects_past_sides_left_without_work(gnd_loaded):
    # Two records stored the old way share the local work "-|mio babbino caro". After the split one
    # side links to the GND work and the other (no composer, its key now alone) links to no work:
    # the emptied work redirects to the one work its former sides still link to.
    conn = gnd_loaded
    _import_old_way(conn, _release(900001, ("A", "Mio babbino caro", "Giacomo Puccini"), ("B", "Erstes", None)),
                    "Mio babbino caro")
    _import_old_way(conn, _release(900002, ("A", "Mio babbino caro", None), ("B", "Zweites", None)),
                    "Mio babbino caro")
    build.build_works(conn)
    [local] = [r["id"] for r in conn.execute("select id from work where origin = 'local'")]
    assert rederive_sides(conn).records_rewritten == 2
    stats = build.build_works(conn)
    assert links(conn, _side_ids(conn, "900002")[0]) == set()
    assert conn.execute("select new_id from work_redirect where old_id = %s", (local,)).fetchone()["new_id"] \
        == gnd_work(conn, "300122241")
    assert stats.local_works_redirected == 1 and stats.emptied_without_successor == 0
    assert conn.execute("select count(*) n from work_recheck").fetchone()["n"] == 0


def test_recheck_keeps_work_with_same_key(gnd_loaded):
    conn = gnd_loaded
    _import_old_way(conn, _release(900001, ("A", "Ein Lied ohne Namen", None), ("B", "Zweites Lied", None)),
                    "Ein Lied ohne Namen / Zweites Lied")
    run_import(conn, discogs, [_release(900002, ("A", "Ein Lied ohne Namen", None), ("B", "Andere Seite", None))],
               complete=False)
    build.build_works(conn)
    [local] = [r["id"] for r in conn.execute("select id from work where origin = 'local'")]
    rederive_sides(conn)
    stats = build.build_works(conn)
    side_a = _side_ids(conn, "900001")[0]
    assert links(conn, side_a) == {(local, "candidate", "local")}
    assert links(conn, _side_ids(conn, "900002")[0]) == {(local, "candidate", "local")}
    assert conn.execute("select count(*) n from work_redirect").fetchone()["n"] == 0
    assert stats.local_works_redirected == 0 and stats.emptied_without_successor == 0
    assert conn.execute("select count(*) n from work_recheck").fetchone()["n"] == 0


def test_recheck_redirects_each_title_to_its_side(gnd_loaded):
    # "Mio babbino caro / Zweites Lied" stored the old way formed two local works with R2's sides;
    # after the split side A links to the GND work and side B to a new local work with composer.
    conn = gnd_loaded
    _import_old_way(conn, _release(900001, ("A", "Mio babbino caro", "Giacomo Puccini"),
                                   ("B", "Zweites Lied", "Bernhard Grün")), "Mio babbino caro / Zweites Lied")
    run_import(conn, discogs, [_release(900002, ("A", "Mio babbino caro", None), ("B", "Zweites Lied", None))],
               complete=False)
    build.build_works(conn)
    old = {r["work_key"]: r["id"] for r in conn.execute("select id, work_key from work where origin = 'local'")}
    assert set(old) == {"-|mio babbino caro", "-|zweites lied"}
    rederive_sides(conn)
    stats = build.build_works(conn)
    side_a, side_b = _side_ids(conn, "900001")
    [(work_b, _, _)] = links(conn, side_b)
    assert work_b not in old.values()
    redirects = {r["old_id"]: r["new_id"] for r in conn.execute("select old_id, new_id from work_redirect")}
    assert redirects == {old["-|mio babbino caro"]: gnd_work(conn, "300122241"), old["-|zweites lied"]: work_b}
    assert stats.local_works_redirected == 2 and stats.emptied_without_successor == 0
    assert conn.execute("select count(*) n from work_recheck").fetchone()["n"] == 0


def test_recheck_counts_empty_work_without_successor_and_keeps_its_row(gnd_loaded):
    # No side of the rewritten record carries the work's title any more: nothing to redirect to.
    conn = gnd_loaded
    _import_old_way(conn, _release(900001, ("A", "Vissi d'arte", "Giacomo Puccini"),
                                   ("B", "Recondita armonia", "Giacomo Puccini")), "Mio babbino caro")
    run_import(conn, discogs, [_release(900002, ("A", "Mio babbino caro", None), ("B", "Andere Seite", None))],
               complete=False)
    build.build_works(conn)
    [local] = [r["id"] for r in conn.execute("select id from work where origin = 'local'")]
    rederive_sides(conn)
    stats = build.build_works(conn)
    assert conn.execute("select count(*) n from work_redirect where old_id = %s", (local,)).fetchone()["n"] == 0
    assert conn.execute("select count(*) n from mention_work where work_id = %s", (local,)).fetchone()["n"] == 0
    assert stats.local_works_redirected == 0 and stats.emptied_without_successor == 1
    # kept, so a later full build retries it
    assert conn.execute("select work_ids from work_recheck").fetchone()["work_ids"] == [local]
    again = build.build_works(conn)
    assert again.emptied_without_successor == 1
    assert conn.execute("select count(*) n from work_recheck").fetchone()["n"] == 1


def test_recheck_rows_kept_on_dry_run_and_partial_build(gnd_loaded):
    conn = gnd_loaded
    _rewritten(conn, ("B", "Mio babbino caro", "Giacomo Puccini"))
    build.build_works(conn, dry_run=True)
    build.build_works(conn, mention_ids=_side_ids(conn, "900001"))
    assert conn.execute("select count(*) n from work_recheck").fetchone()["n"] == 1

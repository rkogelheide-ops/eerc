# Job rederive-sides (#77): Discogs records stored as one whole-release mention are split into sides.

import pytest

from catalogue.importers import discogs
from catalogue.importers.flow import run_import
from catalogue.importers.model import SourceRecord
from catalogue.rederive_sides import rederive_sides, run


def _release(identifiers=()):
    return {"id": 900001, "title": "One / Two", "labels": [], "artists": [], "extraartists": [],
            "released": None, "identifiers": list(identifiers), "formats": [{"qty": "1"}],
            "tracks": [{"position": "A", "title": "One",
                        "extraartists": [{"name": "Writer A", "role": "Written-By", "id": 9}]},
                       {"position": "B", "title": "Two",
                        "extraartists": [{"name": "Writer B", "role": "Written-By"}]}]}


def _store_old_way(conn, identifiers=()) -> int:
    """Import the release, then rewrite its mentions as the code before #77 stored them:
    one mention without side, the release title and the release credits. Returns its id."""
    run_import(conn, discogs, [SourceRecord("900001", _release(identifiers))], complete=False)
    rid = conn.execute("select id from source_record where external_id = '900001'").fetchone()["id"]
    conn.execute("delete from mention where source_record_id = %s", (rid,))
    mid = conn.execute("insert into mention (source_record_id, matrix_raw, side, title, normalizer_version)"
                       " values (%s, '', null, 'One / Two', 'old') returning id", (rid,)).fetchone()["id"]
    conn.execute("insert into mention_person (mention_id, position, name_as_credited, role)"
                 " values (%s, 0, 'Release Credit', 'Vocals')", (mid,))
    conn.commit()
    return mid


def _sides(conn):
    return conn.execute(
        "select m.id, m.side, m.matrix_raw, m.title, m.side_uncertain,"
        " array(select p.name_as_credited from mention_person p where p.mention_id = m.id order by p.position) names"
        " from mention m order by m.side nulls first").fetchall()


def _count(conn, table):
    return conn.execute(f"select count(*) n from {table}").fetchone()["n"]


def test_rewrites_whole_release_mention(catalogue_db):
    _store_old_way(catalogue_db)
    report = rederive_sides(catalogue_db)
    assert [(r["side"], r["matrix_raw"], r["title"], r["side_uncertain"], r["names"]) for r in _sides(catalogue_db)] == [
        ("A", "", "One", False, ["Writer A"]), ("B", "", "Two", False, ["Writer B"])]
    assert (report.records_read, report.records_rewritten, report.mentions_before, report.mentions_after) == (1, 1, 1, 2)


def test_second_run_writes_nothing(catalogue_db):
    _store_old_way(catalogue_db)
    rederive_sides(catalogue_db)
    ids = [r["id"] for r in _sides(catalogue_db)]
    report = rederive_sides(catalogue_db)
    assert report.records_rewritten == 0
    assert [r["id"] for r in _sides(catalogue_db)] == ids


def test_unchanged_record_keeps_ids(catalogue_db):
    ids = [{"type": "Matrix / Runout", "desc": "Side A", "value": "XY 1"},
           {"type": "Matrix / Runout", "desc": "Side B", "value": "XY 2"}]
    run_import(catalogue_db, discogs, [SourceRecord("900001", _release(ids))], complete=False)
    before = [r["id"] for r in _sides(catalogue_db)]
    assert len(before) == 2
    report = rederive_sides(catalogue_db)
    assert (report.records_read, report.records_rewritten) == (1, 0)
    assert [r["id"] for r in _sides(catalogue_db)] == before


def test_work_recheck_rows(catalogue_db):
    mid = _store_old_way(catalogue_db)
    wid = catalogue_db.execute("insert into work (title, origin, status, work_key)"
                               " values ('One / Two', 'local', 'candidate', '|one / two') returning id").fetchone()["id"]
    catalogue_db.execute("insert into mention_work (mention_id, work_id, status, method, build_version)"
                         " values (%s, %s, 'candidate', 'local', 'test')", (mid, wid))
    catalogue_db.execute("insert into mention_work_state (mention_id, digest, unmatched_keys)"
                         " values (%s, 'd', '{|two,|one}')", (mid,))
    catalogue_db.commit()
    report = rederive_sides(catalogue_db)
    assert report.work_recheck_rows == 1
    [row] = catalogue_db.execute("select r.external_id, w.work_ids, w.keys from work_recheck w"
                                 " join source_record r on r.id = w.source_record_id").fetchall()
    assert (row["external_id"], row["work_ids"], row["keys"]) == ("900001", [wid], ["|one", "|two"])


def test_dry_run_writes_nothing(catalogue_db):
    mid = _store_old_way(catalogue_db)
    wid = catalogue_db.execute("insert into work (title, origin, status, work_key)"
                               " values ('One / Two', 'local', 'candidate', '|one / two') returning id").fetchone()["id"]
    catalogue_db.execute("insert into mention_work (mention_id, work_id, status, method, build_version)"
                         " values (%s, %s, 'candidate', 'local', 'test')", (mid, wid))
    catalogue_db.commit()
    before = (_count(catalogue_db, "mention"), _count(catalogue_db, "work_recheck"), _sides(catalogue_db))
    report = rederive_sides(catalogue_db, dry_run=True)
    assert report.records_rewritten == 1   # reported as a real run would
    assert (_count(catalogue_db, "mention"), _count(catalogue_db, "work_recheck"), _sides(catalogue_db)) == before


def test_stops_on_ambiguous_work_decision(catalogue_db):
    _store_old_way(catalogue_db)
    wid = catalogue_db.execute("insert into work (title, origin, status, work_key)"
                               " values ('One', 'local', 'candidate', '|one') returning id").fetchone()["id"]
    catalogue_db.execute("insert into work_link_decision (source_id, external_id, matrix_raw, work_id, status, decided_by)"
                         " select id, '900001', '', %s, 'confirmed', 'test' from source where code = 'discogs'", (wid,))
    catalogue_db.commit()
    with pytest.raises(RuntimeError, match="ask the owner"):
        rederive_sides(catalogue_db)


def test_limit_caps_records_read(catalogue_db):
    _store_old_way(catalogue_db)
    run_import(catalogue_db, discogs, [SourceRecord("900002", {**_release(), "id": 900002})], complete=False)
    assert rederive_sides(catalogue_db, limit=1, batch_size=1).records_read == 1


def test_recordings_emptied_counts_recordings_left_without_mention(catalogue_db):
    # Stored the old way: two side-less values as two mentions; now they go to the two sides in order.
    ids = [{"type": "Matrix / Runout", "desc": "", "value": "XY 1"},
           {"type": "Matrix / Runout", "desc": "", "value": "XY 2"}]
    run_import(catalogue_db, discogs, [SourceRecord("900001", _release(ids))], complete=False)
    catalogue_db.execute("update mention set side = null, side_uncertain = false")
    # a value the current derive no longer yields, alone on its recording
    gone = catalogue_db.execute("insert into recording (matrix_key, family, number) values ('test|gone', 'test', '1') returning id").fetchone()["id"]
    catalogue_db.execute("insert into mention (source_record_id, matrix_raw, normalizer_version, recording_id)"
                         " select source_record_id, 'GONE 1', 'old', %s from mention limit 1", (gone,))
    catalogue_db.commit()
    report = rederive_sides(catalogue_db)
    assert report.records_rewritten == 1
    # XY 1 and XY 2 keep their recordings; GONE 1 is in no new mention, so it has no successor
    assert (report.recordings_emptied, report.recordings_redirected) == (1, 0)
    assert _count(catalogue_db, "recording_redirect") == 0
    assert [(r["side"], r["matrix_raw"], r["side_uncertain"]) for r in _sides(catalogue_db)] == [
        ("A", "XY 1", True), ("B", "XY 2", True)]


def test_run_holds_lock_and_links_credits(catalogue_db, capsys):
    _store_old_way(catalogue_db)
    run(batch_size=10, limit=None, dry_run=False)
    assert "records rewritten" in capsys.readouterr().out
    catalogue_db.rollback()
    linked = catalogue_db.execute("select count(*) n from mention_person where person_id is not null").fetchone()["n"]
    assert linked == 1   # Writer A carries a Discogs id


def test_counts_identifier_sides_not_in_tracks(catalogue_db):
    # "Runout 1" / "Runout 2" on tracks A and B: sides 1 and 2 are not track sides
    _store_old_way(catalogue_db, [{"type": "Matrix / Runout", "desc": "Runout 1", "value": "XY 1"},
                                  {"type": "Matrix / Runout", "desc": "Runout 2", "value": "XY 2"}])
    report = rederive_sides(catalogue_db)
    assert (report.records_rewritten, report.records_sides_not_in_tracks) == (1, 1)


def test_identifier_sides_on_track_sides_are_not_counted(catalogue_db):
    _store_old_way(catalogue_db, [{"type": "Matrix / Runout", "desc": "Runout A", "value": "XY 1"}])
    report = rederive_sides(catalogue_db)
    assert (report.records_rewritten, report.records_sides_not_in_tracks) == (1, 0)


def test_emptied_recordings_extrapolated_from_a_limited_run(catalogue_db):
    _store_old_way(catalogue_db)
    run_import(catalogue_db, discogs, [SourceRecord("900002", {**_release(), "id": 900002})], complete=False)
    report = rederive_sides(catalogue_db, limit=1, batch_size=1, dry_run=True)
    assert (report.records_read, report.records_total) == (1, 2)
    report.recordings_emptied = 300
    assert report.recordings_emptied_estimate == 600


def test_run_with_limit_prints_extrapolated_emptied_recordings(catalogue_db, capsys):
    _store_old_way(catalogue_db)
    run(batch_size=10, limit=1, dry_run=True)
    out = capsys.readouterr().out
    assert "recordings emptied (extrapolated to 1 records): 0" in out
    assert "identifier sides not in tracks: 0" in out


# Release 758373 side A in small: the runout value V was matrix_raw before (unparsed, a raw: key);
# now the parsable label value becomes matrix_raw and V a variant of it.
UNPARSED = "OA 053020♦ 1 R 26677A"
SIDE_A = [{"type": "Matrix / Runout", "desc": "Runout side A", "value": UNPARSED},
          {"type": "Matrix / Runout", "desc": "Label side A", "value": "OA-053020"}]


def _store_unparsed_old_way(conn, own: bool = False) -> int:
    """Store the release with one old mention: V as matrix_raw on its own recording. With own,
    the mention sits on another recording (merged by a link, held by another record too) and
    its own row is the old one. Returns the old recording's id."""
    _store_old_way(conn, SIDE_A)
    old = conn.execute("insert into recording (matrix_key, family, number)"
                       " values ('generic|raw:OA053020♦1R26677A', 'generic', '') returning id").fetchone()["id"]
    if own:
        target = conn.execute("insert into recording (matrix_key, family, number)"
                              " values ('test|target', 'test', '1') returning id").fetchone()["id"]
        conn.execute("update mention set matrix_raw = %s, recording_id = %s, own_recording_id = %s",
                     (UNPARSED, target, old))
        run_import(conn, discogs, [SourceRecord("900002", {**_release(), "id": 900002})], complete=False)
        conn.execute("update mention m set recording_id = %s from source_record r"
                     " where r.id = m.source_record_id and r.external_id = '900002' and m.side = 'A'", (target,))
    else:
        conn.execute("update mention set matrix_raw = %s, recording_id = %s", (UNPARSED, old))
    conn.commit()
    return old


def _side_a(conn):
    return conn.execute("select m.matrix_raw, m.matrix_variants, coalesce(m.own_recording_id, m.recording_id) rid"
                        " from mention m join source_record r on r.id = m.source_record_id"
                        " where r.external_id = '900001' and m.side = 'A'").fetchone()


@pytest.mark.parametrize("own", [False, True])
def test_emptied_recording_redirects_to_successor(catalogue_db, own):
    old = _store_unparsed_old_way(catalogue_db, own)
    report = rederive_sides(catalogue_db)
    side_a = _side_a(catalogue_db)
    assert (side_a["matrix_raw"], side_a["matrix_variants"]) == ("OA-053020", [UNPARSED])
    assert side_a["rid"] not in (None, old)
    assert [(r["old_id"], r["new_id"]) for r in catalogue_db.execute(
        "select old_id, new_id from recording_redirect")] == [(old, side_a["rid"])]
    assert catalogue_db.execute("select count(*) n from recording where id = %s", (old,)).fetchone()["n"] == 0
    assert (report.recordings_redirected, report.recordings_emptied) == (1, 0)


def test_emptied_recording_without_successor_is_counted(catalogue_db):
    _store_old_way(catalogue_db)
    gone = catalogue_db.execute("insert into recording (matrix_key, family, number)"
                                " values ('test|gone', 'test', '1') returning id").fetchone()["id"]
    catalogue_db.execute("update mention set matrix_raw = 'GONE 1', recording_id = %s", (gone,))
    catalogue_db.commit()
    report = rederive_sides(catalogue_db)
    assert (report.recordings_redirected, report.recordings_emptied) == (0, 1)
    assert _count(catalogue_db, "recording_redirect") == 0
    assert catalogue_db.execute("select count(*) n from recording where id = %s", (gone,)).fetchone()["n"] == 1


def test_dry_run_writes_no_redirect(catalogue_db):
    old = _store_unparsed_old_way(catalogue_db)
    report = rederive_sides(catalogue_db, dry_run=True)
    assert report.recordings_redirected == 1   # reported as a real run would
    assert _count(catalogue_db, "recording_redirect") == 0
    assert catalogue_db.execute("select count(*) n from recording where id = %s", (old,)).fetchone()["n"] == 1


def test_run_prints_redirected_recordings(catalogue_db, capsys):
    _store_unparsed_old_way(catalogue_db)
    run(batch_size=10, limit=None, dry_run=True)
    assert "recordings redirected: 1" in capsys.readouterr().out

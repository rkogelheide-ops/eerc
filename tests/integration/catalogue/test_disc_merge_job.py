# Disc merge job: sides of one disc end up on one disc, reversibly (reference cases from the spec).

import pytest
from psycopg.types.json import Jsonb

from catalogue import disc_merge as dm
from catalogue.disc_candidates import record_disc_decision


def record(conn, source, ext, payload, title="Title", withdrawn=False, label=None, matrix=None):
    rid = conn.execute(
        "insert into source_record (source_id, external_id, payload, payload_hash, title, withdrawn_at)"
        " select id, %s, %s, 'h', %s, case when %s then now() end from source where code = %s returning id",
        (ext, Jsonb(payload), title, withdrawn, source)).fetchone()["id"]
    if label:
        conn.execute("insert into record_issue (source_record_id, position, label_id, label_raw, catalog_raw, kind,"
                     " normalizer_version) values (%s, 0, %s, 'L', 'N 1', 'disc', '1')", (rid, label))
    if matrix:
        conn.execute("insert into mention (source_record_id, matrix_raw, normalizer_version, title)"
                     " values (%s, %s, '5', %s)", (rid, matrix, title))
    return rid


def dnb(conn, ext, links=(), **kw):
    df = [["777", "0", "8", [["i", "Erscheint mit"], ["w", f"(DE-101){t}"]]] for t in links]
    return record(conn, "dnb", ext, {"df": df}, **kw)


def slub(conn, ext, view, **kw):
    return record(conn, "slub", ext, {"view": view}, **kw)


def label(conn, lid):
    conn.execute("insert into label (id, name) values (%s, %s)", (lid, f"L{lid}"))
    return lid


def discs(conn):
    return {r["external_id"]: (r["disc_id"], r["own_disc_id"]) for r in conn.execute(
        "select external_id, disc_id, own_disc_id from source_record")}


def redirects(conn):
    return {r["old_id"]: r["new_id"] for r in conn.execute("select old_id, new_id from disc_redirect")}


def test_dnb_side_pair_becomes_one_disc(catalogue_db):
    a = dnb(catalogue_db, "381245691", ["381245705"], title="Pt. 1", matrix="GB 2162")
    b = dnb(catalogue_db, "381245705", title="Pt. 2", matrix="GB 2163")
    own = {r["id"]: r["disc_id"] for r in catalogue_db.execute("select id, disc_id from source_record")}
    counts = dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["381245691"] == (own[a], None)
    assert d["381245705"] == (own[a], own[b])
    assert redirects(catalogue_db) == {own[b]: own[a]}
    assert (counts["records_moved"], counts["redirects_set"], counts["merged_groups"]) == (1, 1, {"dnb": 1})


def test_battistini_sides(catalogue_db):
    both = "Fon-SNP-A 1527 & Fon-SNP-A 7911"
    slub(catalogue_db, "7233", [both, "052305 (Katalognummer)", "85063 (Bestellnummer)"])
    slub(catalogue_db, "8017", [both, "052306 (Katalognummer)", "85063 (Bestellnummer)"])
    slub(catalogue_db, "9755", ["Fon-SNP-A 6472", "052307 (Katalognummer)", "85064 (Bestellnummer)"])
    slub(catalogue_db, "9809", ["Fon-SNP-A 6472", "052308 (Katalognummer)", "85064 (Bestellnummer)"])
    slub(catalogue_db, "1409", ["Fon-SNP-A 6961"])
    slub(catalogue_db, "2609", ["Fon-SNP-A 19632"])
    before = discs(catalogue_db)
    dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["7233"][0] == d["8017"][0] and d["9755"][0] == d["9809"][0]
    assert d["7233"][0] != d["9755"][0]
    for ext in ("1409", "2609"):
        assert d[ext] == (before[ext][0], None)


def test_gigli_couplings_stay_separate(catalogue_db):
    slub(catalogue_db, "11366", ["Fon-SNP-A 1556 & Fon-SNP-A 1600", "1 (Bestellnummer)"])
    slub(catalogue_db, "685", ["Fon-SNP-A 1556 & Fon-SNP-A 1600", "1 (Bestellnummer)"])
    slub(catalogue_db, "12216", ["Fon-SNP-A 17063 & Fon-SNP-A 21947", "2 (Bestellnummer)"])
    slub(catalogue_db, "12824", ["Fon-SNP-A 17063 & Fon-SNP-A 21947", "2 (Bestellnummer)"])
    dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["11366"][0] == d["685"][0] and d["12216"][0] == d["12824"][0]
    assert d["11366"][0] != d["12216"][0]


def pair(conn):
    a = dnb(conn, "d1", ["d2"])
    b = dnb(conn, "d2")
    return a, b


def test_second_run_writes_nothing(catalogue_db):
    pair(catalogue_db)
    dm.build(catalogue_db)
    state = (discs(catalogue_db), redirects(catalogue_db))
    again = dm.build(catalogue_db)
    assert (again["records_moved"], again["records_returned"], again["redirects_set"],
            again["redirects_deleted"]) == (0, 0, 0, 0)
    assert (discs(catalogue_db), redirects(catalogue_db)) == state


def test_rejected_decision_undoes_merge(catalogue_db):
    a, b = pair(catalogue_db)
    before = discs(catalogue_db)
    dm.build(catalogue_db)
    record_disc_decision(catalogue_db, a, b, "rejected", "test")
    counts = dm.build(catalogue_db)
    assert discs(catalogue_db) == {k: (v[0], None) for k, v in before.items()}
    assert redirects(catalogue_db) == {}
    assert catalogue_db.execute("select count(*) n from disc_candidate").fetchone()["n"] == 0
    assert (counts["records_returned"], counts["redirects_deleted"]) == (1, 1)
    assert counts["unmerged"] == {"decision": 1}


def test_confirmed_decision_merges_unlinked_sides(catalogue_db):
    a = dnb(catalogue_db, "d1")
    b = dnb(catalogue_db, "d2")
    record_disc_decision(catalogue_db, a, b, "confirmed", "test")
    dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["d1"][0] == d["d2"][0]


def test_withdrawn_side_keeps_pair_merged(catalogue_db):
    a, b = pair(catalogue_db)
    dm.build(catalogue_db)
    state = (discs(catalogue_db), redirects(catalogue_db))
    catalogue_db.execute("update source_record set withdrawn_at = now() where id = %s", (a,))
    again = dm.build(catalogue_db)
    assert again["records_moved"] == 0 and again["redirects_set"] == 0
    assert (discs(catalogue_db), redirects(catalogue_db)) == state


def test_dry_run_writes_nothing(catalogue_db):
    pair(catalogue_db)
    state = (discs(catalogue_db), redirects(catalogue_db))
    counts = dm.build(catalogue_db, dry_run=True)
    assert counts["records_moved"] == 1 and counts["redirects_set"] == 1
    assert (discs(catalogue_db), redirects(catalogue_db)) == state
    assert catalogue_db.execute("select count(*) n from public_figures").fetchone()["n"] == 0


def test_limit_restricts_records(catalogue_db):
    pair(catalogue_db)
    counts = dm.build(catalogue_db, limit=1, dry_run=True)
    assert counts["records_moved"] == 0


def test_limit_without_dry_run_is_refused(catalogue_db):
    pair(catalogue_db)
    with pytest.raises(ValueError, match="dry_run"):
        dm.build(catalogue_db, limit=1)
    with pytest.raises(SystemExit):
        dm.main(["--limit", "1"])


def test_every_batch_commit_leaves_redirects_consistent(catalogue_db, monkeypatch):
    for i in range(3):
        dnb(catalogue_db, f"a{i}", [f"b{i}"])
        dnb(catalogue_db, f"b{i}")
    catalogue_db.commit()
    real = dm.sync_redirects
    calls = []

    def flaky(conn, discs=None, commit=True):
        if discs is not None:
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("interrupted")
        return real(conn, discs, commit)

    monkeypatch.setattr(dm, "sync_redirects", flaky)
    with pytest.raises(RuntimeError):
        dm.build(catalogue_db, batch_size=1)
    catalogue_db.rollback()
    moved = catalogue_db.execute("select count(*) n from source_record where own_disc_id is not null").fetchone()["n"]
    assert moved == 1
    assert catalogue_db.execute(
        "select count(*) n from source_record o where coalesce(o.own_disc_id, o.disc_id) <> o.disc_id"
        " and not exists (select 1 from source_record u where u.disc_id = coalesce(o.own_disc_id, o.disc_id))"
        " and not exists (select 1 from disc_redirect where old_id = coalesce(o.own_disc_id, o.disc_id))"
    ).fetchone()["n"] == 0
    assert catalogue_db.execute(
        "select count(*) n from disc_redirect where old_id in (select disc_id from source_record)").fetchone()["n"] == 0
    assert catalogue_db.execute("select count(*) n from disc_redirect").fetchone()["n"] == 1


def test_figures_refreshed_only_when_moved(catalogue_db):
    pair(catalogue_db)
    dm.build(catalogue_db)
    assert catalogue_db.execute("select count(*) n from public_figures").fetchone()["n"] > 0
    catalogue_db.execute("delete from public_figures")
    catalogue_db.commit()
    dm.build(catalogue_db)
    assert catalogue_db.execute("select count(*) n from public_figures").fetchone()["n"] == 0


def test_report_lists_unmerged_reasons(catalogue_db):
    dnb(catalogue_db, "t1", ["t2"], title="Triple A")
    dnb(catalogue_db, "t2", ["t3"], title="Triple B")
    dnb(catalogue_db, "t3", title="Triple C")
    l1, l2 = label(catalogue_db, 1), label(catalogue_db, 2)
    dnb(catalogue_db, "x1", ["x2"], label=l1, title="Cross A")
    dnb(catalogue_db, "x2", label=l2, title="Cross B")
    slub(catalogue_db, "m1", ["Fon-SNP-A 1 & Fon-SNP-A 2", "9 (Bestellnummer)"], title="Merged one")
    slub(catalogue_db, "m2", ["Fon-SNP-A 1 & Fon-SNP-A 2", "9 (Bestellnummer)"], title="Merged two")
    sides = dm.load_sides(catalogue_db)
    links, missing = dm.load_links(catalogue_db, sides)
    grouping = dm.group_sides(sides, links, set(), set())
    counts = dm.build(catalogue_db)
    text = dm.report(catalogue_db, counts, grouping, sides)
    assert "size" in text and "cross_label" in text
    assert "Triple A" in text and "Cross B" in text and "Fon-SNP-A 1 & Fon-SNP-A 2" in text
    assert "m1" in text


def test_main_dry_run_prints_report(catalogue_db, capsys):
    pair(catalogue_db)
    catalogue_db.commit()
    dm.main(["--dry-run", "--limit", "10"])
    assert "# Disc merge" in capsys.readouterr().out

# Re-normalisation after a normalize_matrix change: merges, splits, orphans.
# A fake normaliser stands in for a rule change; matrix.py is not touched.

import pytest

from catalogue.decisions import record_decision
from catalogue.importers.flow import run_import
from catalogue.importers.model import MentionData, SourceRecord
from catalogue.labels import default_registry
from catalogue.matrix import MatrixKey, normalize_matrix
from catalogue.matrix_keys import matrix_normalizer_version
from catalogue.renormalize import StaleIssuesError, renormalize

NORMALIZER_VERSION = matrix_normalizer_version(default_registry())


class Holding:
    SOURCE_CODE = "dnb"

    @staticmethod
    def derive(payload):
        return [MentionData(**m) for m in payload["mentions"]]


class Discography(Holding):
    SOURCE_CODE = "discogs"


def rec(external_id, raw, title="Titel"):
    return SourceRecord(external_id, {"mentions": [{
        "matrix_raw": raw, "label": "Odeon", "catalog_no": None, "title": title, "date_text": None,
        "year_from": None, "year_to": None, "catalog_url": None}]})


def fake(mapping):
    """key_for that maps some raw values to other numbers (None = unparseable)."""
    def key_for(row):
        raw = row["matrix_raw"]
        if raw in mapping:
            number = mapping[raw]
            if number is None:
                return MatrixKey(family="lindstrom", raw=raw, scope="lindstrom", uncertain=True)
            return MatrixKey(family="lindstrom", raw=raw, scope="lindstrom", prefix="BE", number=number)
        return normalize_matrix(row["label"], raw)
    return key_for


def recording_of(conn, external_id):
    return conn.execute("select m.recording_id from mention m join source_record r on r.id = m.source_record_id"
                        " where r.external_id = %s", (external_id,)).fetchone()["recording_id"]


def test_up_to_date_mentions_are_untouched(catalogue_db):
    run_import(catalogue_db, Holding, [rec("a", "Be 100")], complete=True)
    result = renormalize(catalogue_db)
    assert result["renormalised"] == 0 and result["merged"] == 0 and result["split"] == 0


def test_two_keys_merge_into_lowest_id(catalogue_db):
    run_import(catalogue_db, Holding, [rec("a", "Be 100"), rec("b", "Be 200")], complete=True)
    r1, r2 = recording_of(catalogue_db, "a"), recording_of(catalogue_db, "b")
    assert r1 < r2
    m_b = catalogue_db.execute("select m.id from mention m join source_record r on r.id = m.source_record_id"
                               " where r.external_id = 'b'").fetchone()["id"]
    record_decision(catalogue_db, m_b, r2, "confirmed", "test")

    result = renormalize(catalogue_db, key_for=fake({"Be 200": "100"}), version="next")
    assert result["renormalised"] == 2 and result["merged"] == 1
    assert recording_of(catalogue_db, "b") == r1
    assert catalogue_db.execute("select count(*) n from recording where id = %s", (r2,)).fetchone()["n"] == 0
    assert catalogue_db.execute("select new_id from recording_redirect where old_id = %s", (r2,)).fetchone()["new_id"] == r1
    assert catalogue_db.execute("select recording_id from link_decision").fetchone()["recording_id"] == r1
    versions = {r["normalizer_version"] for r in catalogue_db.execute("select normalizer_version from mention")}
    assert versions == {"next"}


def test_split_keeps_id_with_anchor_group(catalogue_db):
    run_import(catalogue_db, Holding, [rec("h", "Be 100")], complete=True)
    run_import(catalogue_db, Discography, [rec("d", "Be.100")], complete=True)
    old = recording_of(catalogue_db, "h")
    assert recording_of(catalogue_db, "d") == old

    result = renormalize(catalogue_db, key_for=fake({"Be.100": "101"}), version="next")
    assert result["split"] == 1
    assert recording_of(catalogue_db, "h") == old                       # anchor group keeps the ID
    new = recording_of(catalogue_db, "d")
    assert new != old
    assert catalogue_db.execute("select matrix_key from recording where id = %s", (new,)).fetchone()["matrix_key"] \
        == "lindstrom|BE|101|"
    assert catalogue_db.execute("select count(*) n from recording_split where from_id = %s and to_id = %s",
                                (old, new)).fetchone()["n"] == 1
    assert any(str(old) in n and str(new) in n for n in result["notes"])
    note = catalogue_db.execute("select note from import_run where source_id is null").fetchone()["note"]
    assert str(new) in note


def test_value_no_longer_parsed_keeps_recording_under_raw_key(catalogue_db):
    # A value that stops parsing still has a matrix number: its recording keeps the ID
    # and takes the raw key.
    run_import(catalogue_db, Holding, [rec("a", "Be 100")], complete=True)
    old = recording_of(catalogue_db, "a")
    renormalize(catalogue_db, key_for=fake({"Be 100": None}), version="next")
    assert recording_of(catalogue_db, "a") == old
    assert catalogue_db.execute("select matrix_key from recording where id = %s",
                                (old,)).fetchone()["matrix_key"] == "lindstrom|raw:Be100"


def test_orphaned_recording_is_kept(catalogue_db):
    # A value that stops being a matrix number at all (no digit) leaves the recording.
    run_import(catalogue_db, Holding, [rec("a", "Be 100")], complete=True)
    old = recording_of(catalogue_db, "a")
    no_number = lambda row: MatrixKey(family="lindstrom", raw="-", scope="lindstrom", uncertain=True)
    renormalize(catalogue_db, key_for=no_number, version="next")
    assert recording_of(catalogue_db, "a") is None
    assert catalogue_db.execute("select count(*) n from recording where id = %s", (old,)).fetchone()["n"] == 1


def test_rename_when_whole_recording_moves(catalogue_db):
    run_import(catalogue_db, Holding, [rec("a", "Be 100")], complete=True)
    old = recording_of(catalogue_db, "a")
    renormalize(catalogue_db, key_for=fake({"Be 100": "150"}), version="next")
    assert recording_of(catalogue_db, "a") == old
    assert catalogue_db.execute("select matrix_key from recording where id = %s", (old,)).fetchone()["matrix_key"] \
        == "lindstrom|BE|150|"


def test_anchor_moves_while_up_to_date_mentions_stay(catalogue_db):
    # Mixed versions: only the holding (anchor) mention is stale and gets a new key.
    run_import(catalogue_db, Holding, [rec("h", "Be 100")], complete=True)
    run_import(catalogue_db, Discography, [rec("d", "Be.100")], complete=True)
    old = recording_of(catalogue_db, "h")
    catalogue_db.execute("update mention m set normalizer_version = 'old' from source_record r"
                         " where r.id = m.source_record_id and r.external_id = 'h'")
    catalogue_db.commit()
    result = renormalize(catalogue_db, key_for=fake({"Be 100": "150"}), version=NORMALIZER_VERSION)
    assert result["renormalised"] == 1
    assert recording_of(catalogue_db, "h") == old
    other = recording_of(catalogue_db, "d")
    assert other != old
    assert catalogue_db.execute("select matrix_key from recording where id = %s", (other,)).fetchone()["matrix_key"] \
        == "lindstrom|BE|100|"
    assert result["split"] == 1


def test_hand_link_to_other_key_does_not_move_recording(catalogue_db):
    # c (Be 300) is linked by hand to a's recording (Be 100); b holds Be 300 itself.
    # A version bump with an unchanged normaliser must change nothing: the hand link
    # neither renames a's recording nor merges b's into it.
    run_import(catalogue_db, Holding, [rec("a", "Be 100"), rec("b", "Be 300", title="Other")], complete=True)
    run_import(catalogue_db, Discography, [rec("c", "Be 300")], complete=True)
    ra, rb = recording_of(catalogue_db, "a"), recording_of(catalogue_db, "b")
    m_c = catalogue_db.execute("select m.id from mention m join source_record r on r.id = m.source_record_id"
                               " where r.external_id = 'c'").fetchone()["id"]
    record_decision(catalogue_db, m_c, ra, "confirmed", "test")
    before = catalogue_db.execute("select id, matrix_key from recording order by id").fetchall()

    result = renormalize(catalogue_db, version="next")

    assert result["merged"] == 0 and result["split"] == 0
    assert catalogue_db.execute("select id, matrix_key from recording order by id").fetchall() == before
    assert (recording_of(catalogue_db, "a"), recording_of(catalogue_db, "b"), recording_of(catalogue_db, "c")) \
        == (ra, rb, ra)


def test_raw_recording_moves_to_parsed_key_and_keeps_resolving(catalogue_db):
    # A later rule parses a value that had a raw-key recording: the recording takes
    # the parsed key (same ID) or merges into the existing one with a redirect.
    run_import(catalogue_db, Holding, [rec("a", "T. M 52462"), rec("b", "Be 100")], complete=True)
    raw_id, parsed_id = recording_of(catalogue_db, "a"), recording_of(catalogue_db, "b")
    assert raw_id is not None
    assert "|raw:" in catalogue_db.execute("select matrix_key from recording where id = %s",
                                           (raw_id,)).fetchone()["matrix_key"]
    renormalize(catalogue_db, key_for=fake({"T. M 52462": "100"}), version="next")
    survivor = recording_of(catalogue_db, "a")
    assert survivor == recording_of(catalogue_db, "b") and survivor in (raw_id, parsed_id)
    if survivor != raw_id:
        assert catalogue_db.execute("select new_id from recording_redirect where old_id = %s",
                                    (raw_id,)).fetchone()["new_id"] == survivor


def test_raw_recording_with_up_to_date_anchor_keeps_its_key(catalogue_db):
    # One mention of a raw-key recording is up to date, another is stale and now parses:
    # the recording keeps its raw key for the up-to-date one (no empty "<scope>|raw:" key).
    run_import(catalogue_db, Holding, [rec("a", "T. M 52462"), rec("b", "T.M.52462")], complete=True)
    rid = recording_of(catalogue_db, "a")
    assert rid == recording_of(catalogue_db, "b")
    key = catalogue_db.execute("select matrix_key from recording where id = %s", (rid,)).fetchone()["matrix_key"]
    catalogue_db.execute("update mention set normalizer_version = 'old' where source_record_id ="
                         " (select id from source_record where external_id = 'b')")
    catalogue_db.commit()
    renormalize(catalogue_db, key_for=fake({"T.M.52462": "100"}), version=NORMALIZER_VERSION)
    assert recording_of(catalogue_db, "a") == rid
    assert catalogue_db.execute("select matrix_key from recording where id = %s",
                                (rid,)).fetchone()["matrix_key"] == key


# --- Batches (issue #104: every mention is re-keyed once) -----------------------------

MERGE_AND_SPLIT = {"Be 200": "100", "Be.300": "301", "Be 500": None}


def batch_fixture(conn):
    run_import(conn, Holding, [rec("a", "Be 100"), rec("b", "Be 200"), rec("c", "Be 300"),
                               rec("e", "Be 500"), rec("f", "Be 600")], complete=True)
    run_import(conn, Discography, [rec("d", "Be.300"), rec("g", "Be 200")], complete=True)


def grouping(conn):
    """Which records share a recording, independent of the IDs."""
    rows = conn.execute("select r.external_id, m.recording_id, rc.matrix_key from mention m"
                        " join source_record r on r.id = m.source_record_id"
                        " left join recording rc on rc.id = m.recording_id order by r.external_id").fetchall()
    return {r["external_id"]: (r["matrix_key"], sorted(x["external_id"] for x in rows
                                                       if x["recording_id"] == r["recording_id"]))
            for r in rows}


def test_batches_give_same_result_as_one_batch(catalogue_db):
    batch_fixture(catalogue_db)
    renormalize(catalogue_db, key_for=fake(MERGE_AND_SPLIT), version="next", batch_size=1000)
    one = grouping(catalogue_db)
    catalogue_db.execute("update mention set normalizer_version = 'old'")
    catalogue_db.commit()
    renormalize(catalogue_db, key_for=fake(MERGE_AND_SPLIT), version="again", batch_size=1)
    assert grouping(catalogue_db) == one
    assert one["b"] == one["a"]                       # Be 200 merged into Be 100
    assert one["d"][0] == "lindstrom|BE|301|"         # Be.300 split from Be 300


def test_small_batches_match_one_batch_on_fresh_data(catalogue_db):
    batch_fixture(catalogue_db)
    result = renormalize(catalogue_db, key_for=fake(MERGE_AND_SPLIT), version="next", batch_size=1)
    assert result["batches"] > 1
    assert grouping(catalogue_db)["b"] == grouping(catalogue_db)["a"]
    assert grouping(catalogue_db)["g"] == grouping(catalogue_db)["a"]
    left = catalogue_db.execute("select count(*) n from mention where normalizer_version <> 'next'").fetchone()["n"]
    assert left == 0


def empty(conn):
    """Empty the catalogue tables like the catalogue_db fixture does (IDs restart)."""
    tables = [r["tablename"] for r in conn.execute("select tablename from pg_tables where schemaname = 'public'")
              if r["tablename"] not in ("source", "schema_migrations")]
    conn.execute("truncate " + ", ".join(f'"{t}"' for t in tables) + " restart identity cascade")
    conn.commit()


def test_interrupted_run_resumes(catalogue_db):
    # The same starting state twice: one uninterrupted run, one stopped after one batch
    # and started again. Both must end with the same recordings.
    batch_fixture(catalogue_db)
    renormalize(catalogue_db, key_for=fake(MERGE_AND_SPLIT), version="next", batch_size=1)
    uninterrupted = grouping(catalogue_db)
    empty(catalogue_db)
    batch_fixture(catalogue_db)
    first = renormalize(catalogue_db, key_for=fake(MERGE_AND_SPLIT), version="next", batch_size=1, limit=1)
    assert 0 < first["renormalised"] < 7
    renormalize(catalogue_db, key_for=fake(MERGE_AND_SPLIT), version="next", batch_size=1)
    assert grouping(catalogue_db) == uninterrupted


def test_hand_confirmed_survives_merge_across_batches(catalogue_db):
    batch_fixture(catalogue_db)
    r_b = recording_of(catalogue_db, "b")
    m_b = catalogue_db.execute("select m.id from mention m join source_record r on r.id = m.source_record_id"
                               " where r.external_id = 'b'").fetchone()["id"]
    record_decision(catalogue_db, m_b, r_b, "confirmed", "test")
    renormalize(catalogue_db, key_for=fake(MERGE_AND_SPLIT), version="next", batch_size=1)
    survivor = recording_of(catalogue_db, "a")
    assert recording_of(catalogue_db, "b") == survivor
    assert catalogue_db.execute("select recording_id from link_decision").fetchone()["recording_id"] == survivor


def test_dry_run_writes_nothing(catalogue_db):
    batch_fixture(catalogue_db)
    before = grouping(catalogue_db)
    result = renormalize(catalogue_db, key_for=fake(MERGE_AND_SPLIT), version="next", batch_size=2, dry_run=True)
    assert result["renormalised"] == 7 and result["merged"] >= 1
    assert grouping(catalogue_db) == before
    assert catalogue_db.execute("select count(*) n from mention where normalizer_version = 'next'").fetchone()["n"] == 0


def test_catno_mention_loses_recording(catalogue_db):
    run_import(catalogue_db, Holding, [SourceRecord("x", {"mentions": [{
        "matrix_raw": "3196-B", "label": "Brunswick", "catalog_no": "3196", "title": "T", "date_text": None,
        "year_from": None, "year_to": None, "catalog_url": None}]})], complete=True)
    # Imported before the rule: give it the raw-key recording the old rules made.
    rid = catalogue_db.execute("insert into recording (matrix_key, family, number) values"
                               " ('generic:brunswick||3196|B', 'generic', '3196') returning id").fetchone()["id"]
    catalogue_db.execute("update mention set recording_id = %s, normalizer_version = 'old'", (rid,))
    catalogue_db.commit()
    renormalize(catalogue_db)
    assert recording_of(catalogue_db, "x") is None


def test_refuses_while_issue_rows_are_stale(catalogue_db):
    # The label IDs come from record_issue, which only catalog-keys brings up to date:
    # after a labels.csv change they may be stale, so the job asks for catalog-keys first.
    batch_fixture(catalogue_db)
    catalogue_db.execute("insert into record_issue (source_record_id, position, label_raw, normalizer_version)"
                         " select id, 0, 'Odeon', 'old' from source_record limit 1")
    catalogue_db.execute("update mention set normalizer_version = 'old'")
    catalogue_db.commit()
    with pytest.raises(StaleIssuesError):
        renormalize(catalogue_db)
    assert catalogue_db.execute("select count(*) n from mention where normalizer_version <> 'old'").fetchone()["n"] == 0

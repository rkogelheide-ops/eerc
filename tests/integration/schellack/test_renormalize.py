# Re-normalisation after a normalize_matrix change: merges, splits, orphans.
# A fake normaliser stands in for a rule change; matrix.py is not touched.

from schellack.decisions import record_decision
from schellack.importers.flow import run_import
from schellack.importers.model import MentionData, SourceRecord
from schellack.matrix import NORMALIZER_VERSION, MatrixKey, normalize_matrix
from schellack.renormalize import renormalize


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
    """Normaliser that maps some raw values to other numbers (None = unparseable)."""
    def normalize(label, raw):
        if raw in mapping:
            number = mapping[raw]
            if number is None:
                return MatrixKey(family="lindstrom", raw=raw, scope="lindstrom", uncertain=True)
            return MatrixKey(family="lindstrom", raw=raw, scope="lindstrom", prefix="BE", number=number)
        return normalize_matrix(label, raw)
    return normalize


def recording_of(conn, external_id):
    return conn.execute("select m.recording_id from mention m join source_record r on r.id = m.source_record_id"
                        " where r.external_id = %s", (external_id,)).fetchone()["recording_id"]


def test_up_to_date_mentions_are_untouched(schellack_db):
    run_import(schellack_db, Holding, [rec("a", "Be 100")], complete=True)
    result = renormalize(schellack_db)
    assert result["renormalised"] == 0 and result["merged"] == 0 and result["split"] == 0


def test_two_keys_merge_into_lowest_id(schellack_db):
    run_import(schellack_db, Holding, [rec("a", "Be 100"), rec("b", "Be 200")], complete=True)
    r1, r2 = recording_of(schellack_db, "a"), recording_of(schellack_db, "b")
    assert r1 < r2
    m_b = schellack_db.execute("select m.id from mention m join source_record r on r.id = m.source_record_id"
                               " where r.external_id = 'b'").fetchone()["id"]
    record_decision(schellack_db, m_b, r2, "confirmed", "test")

    result = renormalize(schellack_db, normalize=fake({"Be 200": "100"}), version="next")
    assert result["renormalised"] == 2 and result["merged"] == 1
    assert recording_of(schellack_db, "b") == r1
    assert schellack_db.execute("select count(*) n from recording where id = %s", (r2,)).fetchone()["n"] == 0
    assert schellack_db.execute("select new_id from recording_redirect where old_id = %s", (r2,)).fetchone()["new_id"] == r1
    assert schellack_db.execute("select recording_id from link_decision").fetchone()["recording_id"] == r1
    versions = {r["normalizer_version"] for r in schellack_db.execute("select normalizer_version from mention")}
    assert versions == {"next"}


def test_split_keeps_id_with_anchor_group(schellack_db):
    run_import(schellack_db, Holding, [rec("h", "Be 100")], complete=True)
    run_import(schellack_db, Discography, [rec("d", "Be.100")], complete=True)
    old = recording_of(schellack_db, "h")
    assert recording_of(schellack_db, "d") == old

    result = renormalize(schellack_db, normalize=fake({"Be.100": "101"}), version="next")
    assert result["split"] == 1
    assert recording_of(schellack_db, "h") == old                       # anchor group keeps the ID
    new = recording_of(schellack_db, "d")
    assert new != old
    assert schellack_db.execute("select matrix_key from recording where id = %s", (new,)).fetchone()["matrix_key"] \
        == "lindstrom|BE|101|"
    assert schellack_db.execute("select count(*) n from recording_split where from_id = %s and to_id = %s",
                                (old, new)).fetchone()["n"] == 1
    assert any(str(old) in n and str(new) in n for n in result["notes"])
    note = schellack_db.execute("select note from import_run where source_id is null").fetchone()["note"]
    assert str(new) in note


def test_orphaned_recording_is_kept(schellack_db):
    run_import(schellack_db, Holding, [rec("a", "Be 100")], complete=True)
    old = recording_of(schellack_db, "a")
    renormalize(schellack_db, normalize=fake({"Be 100": None}), version="next")
    assert recording_of(schellack_db, "a") is None
    assert schellack_db.execute("select count(*) n from recording where id = %s", (old,)).fetchone()["n"] == 1


def test_rename_when_whole_recording_moves(schellack_db):
    run_import(schellack_db, Holding, [rec("a", "Be 100")], complete=True)
    old = recording_of(schellack_db, "a")
    renormalize(schellack_db, normalize=fake({"Be 100": "150"}), version="next")
    assert recording_of(schellack_db, "a") == old
    assert schellack_db.execute("select matrix_key from recording where id = %s", (old,)).fetchone()["matrix_key"] \
        == "lindstrom|BE|150|"


def test_anchor_moves_while_up_to_date_mentions_stay(schellack_db):
    # Mixed versions: only the holding (anchor) mention is stale and gets a new key.
    run_import(schellack_db, Holding, [rec("h", "Be 100")], complete=True)
    run_import(schellack_db, Discography, [rec("d", "Be.100")], complete=True)
    old = recording_of(schellack_db, "h")
    schellack_db.execute("update mention m set normalizer_version = 'old' from source_record r"
                         " where r.id = m.source_record_id and r.external_id = 'h'")
    schellack_db.commit()
    result = renormalize(schellack_db, normalize=fake({"Be 100": "150"}), version=NORMALIZER_VERSION)
    assert result["renormalised"] == 1
    assert recording_of(schellack_db, "h") == old
    other = recording_of(schellack_db, "d")
    assert other != old
    assert schellack_db.execute("select matrix_key from recording where id = %s", (other,)).fetchone()["matrix_key"] \
        == "lindstrom|BE|100|"
    assert result["split"] == 1

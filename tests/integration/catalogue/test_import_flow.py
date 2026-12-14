# Shared import flow: write records, derive mentions, link them to recordings.

import copy
import json

from catalogue.decisions import record_decision
from catalogue.importers import discogs, dnb, slub
from catalogue.importers.flow import run_import
from catalogue.labels import default_registry
from catalogue.matrix import normalize_matrix
from catalogue.matrix_keys import matrix_normalizer_version
from catalogue.importers.model import MentionData, SourceRecord
from catalogue.linking import TITLE_THRESHOLD, title_similarity
from tests.catalogue_helpers import FIXTURES

DNB_FIXTURE_IDS = ["382109805", "382109791", "380620553", "1123240140", "380831171", "38074970X", "380749696"]
OVERLAPS = [("380831171", "EJW2JRJ6S4CGJJDYTW7DPKC6CEID6LD4"),
            ("38074970X", "73KZPYGGECVZKI2V7NRQNPVHD6DPXB6H"),
            ("380749696", "6KJQHIBCZZ32RN5J6QKXH7A55TXLLAC7")]


class Synthetic:
    """Test importer: the payload carries the mentions as plain dicts."""
    SOURCE_CODE = "dnb"

    @staticmethod
    def derive(payload):
        return [MentionData(**m) for m in payload["mentions"]]


def mention(raw, label="Odeon", title="Titel"):
    return {"matrix_raw": raw, "label": label, "catalog_no": None, "title": title, "date_text": None,
            "year_from": None, "year_to": None, "catalog_url": None}


def recording_by_key(conn, key):
    return conn.execute("select * from recording where matrix_key = %s", (key,)).fetchone()


def mentions_of(conn, external_id):
    return conn.execute(
        "select m.* from mention m join source_record r on r.id = m.source_record_id"
        " where r.external_id = %s order by m.id", (external_id,)).fetchall()


def dnb_records():
    return list(dnb.read(FIXTURES))


def test_first_run_creates_records_mentions_copies(catalogue_db):
    stats = run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    assert stats.n_new == len(DNB_FIXTURE_IDS) and stats.n_withdrawn == 0
    rec = recording_by_key(catalogue_db, "lindstrom|BE|10110|")
    assert rec is not None and (rec["family"], rec["prefix"], rec["number"]) == ("lindstrom", "BE", "10110")
    [m] = [m for m in mentions_of(catalogue_db, "382109805") if m["matrix_raw"] == "Be 10110-0"]
    assert m["recording_id"] == rec["id"] and m["link_status"] == "confirmed"
    assert m["normalizer_version"] and m["matrix_uncertain"] is False
    n = catalogue_db.execute("select count(*) n from copy c join mention m on m.id = c.mention_id"
                             " join source_record r on r.id = m.source_record_id"
                             " where r.external_id = '382109805'").fetchone()["n"]
    assert n == 2   # one copy per mention
    run = catalogue_db.execute("select * from import_run where id = %s", (stats.run_id,)).fetchone()
    assert run["status"] == "done" and run["n_new"] == len(DNB_FIXTURE_IDS)


def test_reproduction_record_has_no_mention(catalogue_db):
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    assert mentions_of(catalogue_db, "1123240140") == []


def test_same_matrix_twice_in_one_record_is_one_mention(catalogue_db):
    record = SourceRecord("synthetic-1", {"mentions": [mention("xBe 377-2"), mention("Be 377")]})
    run_import(catalogue_db, Synthetic, [record], complete=False)
    [m] = mentions_of(catalogue_db, "synthetic-1")
    assert (m["matrix_raw"], m["matrix_variants"], m["take"]) == ("xBe 377-2", ["Be 377"], 2)


def test_slub_and_dnb_share_a_recording(catalogue_db):
    run_import(catalogue_db, slub, slub.read(FIXTURES), complete=True)
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    for idn, item in OVERLAPS:
        [s] = mentions_of(catalogue_db, item)
        d = next(m for m in mentions_of(catalogue_db, idn) if m["recording_id"] == s["recording_id"])
        assert s["link_status"] == "confirmed"          # SLUB record is older: the anchor
        expected = "confirmed" if title_similarity(d["title"], s["title"]) >= TITLE_THRESHOLD else "candidate"
        assert d["link_status"] == expected


def test_discogs_mention_creates_no_copy(catalogue_db):
    run_import(catalogue_db, discogs, discogs.read(FIXTURES), complete=True)
    assert catalogue_db.execute("select count(*) n from mention").fetchone()["n"] > 0
    assert catalogue_db.execute("select count(*) n from copy").fetchone()["n"] == 0


def test_unparsed_matrix_gets_raw_recording(catalogue_db):      # Review Focus 4
    # Every statement with a matrix number is a recording; a value the rules cannot
    # parse is keyed by its compact raw text. No number at all: no recording.
    assert not normalize_matrix("Homocord", "T. M 52462").number
    record = SourceRecord("synthetic-1", {"mentions": [
        mention(""), mention("-"), mention("   "), mention("T. M 52462", label="Homocord")]})
    run_import(catalogue_db, Synthetic, [record], complete=False)
    ms = mentions_of(catalogue_db, "synthetic-1")
    assert len(ms) == 4
    assert all(r["recording_id"] is None for r in ms[:3])
    rec = catalogue_db.execute("select * from recording where id = %s", (ms[3]["recording_id"],)).fetchone()
    assert rec["matrix_key"] == "label:21|raw:TM52462" and rec["number"] == ""
    assert ms[3]["matrix_uncertain"]


class SyntheticDiscogs(Synthetic):
    SOURCE_CODE = "discogs"


def test_same_unparsed_matrix_from_two_sources_shares_recording(catalogue_db):
    run_import(catalogue_db, Synthetic, [SourceRecord("h1", {"mentions": [
        mention("T. M 52462", label="Homocord", title="Kaiser-Friedrich-Marsch")]})], complete=False)
    run_import(catalogue_db, SyntheticDiscogs, [SourceRecord("d1", {"mentions": [
        mention("T.M.52462", label="Homocord", title="Kaiser-Friedrich-Marsch")]})], complete=False)
    a, b = mentions_of(catalogue_db, "h1")[0], mentions_of(catalogue_db, "d1")[0]
    assert a["recording_id"] is not None and a["recording_id"] == b["recording_id"]


def test_second_identical_run_changes_nothing(catalogue_db):
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    stats = run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    assert (stats.n_new, stats.n_changed, stats.n_unchanged) == (0, 0, len(DNB_FIXTURE_IDS))


def _changed(records, external_id):
    out = []
    for r in records:
        payload = copy.deepcopy(r.payload)
        if r.external_id == external_id:
            payload["df"].append(["500", " ", " ", [["a", "Neue Anmerkung"]]])
        out.append(SourceRecord(r.external_id, payload))
    return out


def test_confirmed_decision_survives_change(catalogue_db):
    run_import(catalogue_db, dnb, dnb_records(), complete=True)
    m = next(m for m in mentions_of(catalogue_db, "382109805") if m["matrix_raw"] == "Be 10110-0")
    other = recording_by_key(catalogue_db, "lindstrom|B|8238|")
    record_decision(catalogue_db, m["id"], other["id"], "confirmed", "test")
    stats = run_import(catalogue_db, dnb, _changed(dnb_records(), "382109805"), complete=True)
    assert stats.n_changed == 1
    m2 = next(m for m in mentions_of(catalogue_db, "382109805") if m["matrix_raw"] == "Be 10110-0")
    assert m2["id"] != m["id"]
    assert (m2["recording_id"], m2["link_status"], m2["link_method"]) == (other["id"], "confirmed", "manual")


def test_rejected_decision_survives_rerun(catalogue_db):
    run_import(catalogue_db, dnb, dnb_records(), complete=True)
    m = next(m for m in mentions_of(catalogue_db, "382109805") if m["matrix_raw"] == "Be 10110-0")
    record_decision(catalogue_db, m["id"], m["recording_id"], "rejected", "test", reason="wrong side")
    m1 = next(x for x in mentions_of(catalogue_db, "382109805") if x["matrix_raw"] == "Be 10110-0")
    assert (m1["recording_id"], m1["link_status"]) == (None, "rejected")
    run_import(catalogue_db, dnb, _changed(dnb_records(), "382109805"), complete=True)
    m2 = next(x for x in mentions_of(catalogue_db, "382109805") if x["matrix_raw"] == "Be 10110-0")
    assert (m2["recording_id"], m2["link_status"]) == (None, "rejected")


def test_payload_is_stored_unchanged(catalogue_db):
    records = dnb_records()
    run_import(catalogue_db, dnb, records, complete=True)
    row = catalogue_db.execute("select payload from source_record where external_id = '382109805'").fetchone()
    original = next(r.payload for r in records if r.external_id == "382109805")
    assert json.dumps(row["payload"], sort_keys=True) == json.dumps(original, sort_keys=True)


def test_import_fills_role_columns(catalogue_db):
    run_import(catalogue_db, slub, slub.read(FIXTURES), complete=True)
    row = catalogue_db.execute("select role_category, role_term from mention_person"
                               " where role = 'Interpret, Tenor' limit 1").fetchone()
    assert (row["role_category"], row["role_term"]) == ("vocal", "tenor")


def test_run_stats_recordings(catalogue_db):
    stats = run_import(catalogue_db, slub, slub.read(FIXTURES), complete=True)
    expected = {r["recording_id"] for r in catalogue_db.execute(
        "select recording_id from mention where recording_id is not null")}
    assert stats.recordings and stats.recordings == expected


def record_row(conn, external_id):
    return conn.execute("select * from source_record where external_id = %s", (external_id,)).fetchone()


def test_new_record_gets_disc_and_title(catalogue_db):
    records = list(discogs.read(FIXTURES))
    run_import(catalogue_db, discogs, records, complete=True)
    rec = next(r for r in records if r.external_id == "372679")
    row = record_row(catalogue_db, "372679")
    assert row["disc_id"] is not None
    assert row["title"] == rec.payload["title"]


def test_changed_payload_keeps_disc(catalogue_db):
    records = list(discogs.read(FIXTURES))
    run_import(catalogue_db, discogs, records, complete=True)
    before = record_row(catalogue_db, "372679")
    old_mentions = {m["id"] for m in mentions_of(catalogue_db, "372679")}
    changed = []
    for r in records:
        payload = copy.deepcopy(r.payload)
        if r.external_id == "372679":
            payload["title"] = "Flamingo / Sleep (new title)"
        changed.append(SourceRecord(r.external_id, payload))
    stats = run_import(catalogue_db, discogs, changed, complete=True)
    assert stats.n_changed == 1
    after = record_row(catalogue_db, "372679")
    assert after["disc_id"] == before["disc_id"]
    assert after["title"] == "Flamingo / Sleep (new title)"
    assert not old_mentions & {m["id"] for m in mentions_of(catalogue_db, "372679")}


def test_importer_without_record_title_leaves_title_empty(catalogue_db):
    run_import(catalogue_db, Synthetic, [SourceRecord("synthetic-t", {"mentions": [mention("")]})],
               complete=False)
    row = record_row(catalogue_db, "synthetic-t")
    assert row["disc_id"] is not None and row["title"] is None


# --- Issue rows (label + catalogue-number keys) ------------------------------

def _issues(conn, external_id):
    return [dict(r) for r in conn.execute(
        "select i.position, i.label_raw, i.catalog_raw, i.label_id, i.catalog_key, i.catalog_body, i.kind,"
        " i.uncertain, i.normalizer_version, r.issues_version from record_issue i"
        " join source_record r on r.id = i.source_record_id where r.external_id = %s order by i.position",
        (external_id,))]


def test_import_writes_issue_rows(catalogue_db):
    from catalogue.catalog import catalog_normalizer_version
    from catalogue.labels import default_registry
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    version = catalog_normalizer_version(default_registry())
    rows = _issues(catalogue_db, "380831171")
    assert [(r["label_raw"], r["catalog_raw"]) for r in rows] == [("Parlophon (LC 0020)", "R 20143"),
                                                                  ("Parlophone", None)]
    assert rows[0]["label_id"] == 4 and rows[0]["catalog_key"] == "label:4|R|20143|"
    assert rows[0]["catalog_body"] == "R|20143|"
    assert rows[1]["catalog_key"] is None
    assert {r["normalizer_version"] for r in rows} == {version}
    missing = catalogue_db.execute("select count(*) n from source_record where issues_version is distinct from %s",
                                   (version,)).fetchone()["n"]
    assert missing == 0


def test_placeholder_label_row_has_no_key(catalogue_db):
    rec = SourceRecord("ph-1", {"mentions": [dict(mention("Be 1"), label="ZZ [Label unbekannt] (LC 0758)",
                                                  catalog_no="1234")]})
    run_import(catalogue_db, Synthetic, [rec], complete=False)
    rows = _issues(catalogue_db, "ph-1")
    assert [(r["label_raw"], r["catalog_raw"], r["catalog_key"]) for r in rows] == [
        ("ZZ [Label unbekannt] (LC 0758)", "1234", None)]


def test_reimport_with_changed_payload_replaces_issue_rows(catalogue_db):
    rec = SourceRecord("re-1", {"mentions": [dict(mention("Be 1"), catalog_no="O-100"),
                                             dict(mention("Be 2"), catalog_no="O-100")]})
    run_import(catalogue_db, Synthetic, [rec], complete=False)
    assert [r["catalog_key"] for r in _issues(catalogue_db, "re-1")] == ["label:3|O|100|"]
    changed = SourceRecord("re-1", {"mentions": [dict(mention("Be 1"), catalog_no="O-101")]})
    run_import(catalogue_db, Synthetic, [changed], complete=False)
    assert [r["catalog_key"] for r in _issues(catalogue_db, "re-1")] == ["label:3|O|101|"]


def test_registry_label_spellings_share_one_recording(catalogue_db):
    # Issue #104: the label registry decides the key scope, not the label text.
    run_import(catalogue_db, Synthetic, [
        SourceRecord("v1", {"mentions": [mention("EV 87044", label="Victor (LC 0038)")]}),
        SourceRecord("v2", {"mentions": [dict(mention("EV 87044", label="Victor"), discogs_label_id=61808)]}),
    ], complete=False)
    [a], [b] = mentions_of(catalogue_db, "v1"), mentions_of(catalogue_db, "v2")
    assert a["recording_id"] == b["recording_id"]
    assert recording_by_key(catalogue_db, "label:14|EV|87044|")["id"] == a["recording_id"]
    assert a["normalizer_version"] == matrix_normalizer_version(default_registry())


def test_catalogue_number_value_gets_no_recording(catalogue_db):
    run_import(catalogue_db, Synthetic, [
        SourceRecord("b1", {"mentions": [dict(mention("3196-B", label="Brunswick"), catalog_no="3196")]}),
    ], complete=False)
    [m] = mentions_of(catalogue_db, "b1")
    assert m["recording_id"] is None


def _discogs_release(identifiers):
    return {"id": 900001, "title": "One / Two", "labels": [], "artists": [], "extraartists": [],
            "released": None, "identifiers": identifiers, "formats": [{"qty": "1"}],
            "tracks": [{"position": "A", "title": "One",
                        "extraartists": [{"name": "X", "role": "Written-By", "id": 9}]},
                       {"position": "B", "title": "Two", "extraartists": []}]}


def _side_rows(conn, external_id):
    return conn.execute(
        "select m.side, m.matrix_raw, m.title, m.side_uncertain from mention m join source_record r"
        " on r.id = m.source_record_id where r.external_id = %s order by m.side", (external_id,)).fetchall()


def test_discogs_release_without_matrix_imports_two_side_mentions(catalogue_db):
    run_import(catalogue_db, discogs, [SourceRecord("900001", _discogs_release([]))], complete=False)
    rows = _side_rows(catalogue_db, "900001")
    assert [(r["side"], r["matrix_raw"], r["title"], r["side_uncertain"]) for r in rows] == [
        ("A", "", "One", False), ("B", "", "Two", False)]


def test_side_uncertain_is_stored(catalogue_db):
    ids = [{"type": "Matrix / Runout", "desc": "", "value": "XY 1"},
           {"type": "Matrix / Runout", "desc": "", "value": "XY 2"}]
    run_import(catalogue_db, discogs, [SourceRecord("900001", _discogs_release(ids))], complete=False)
    rows = _side_rows(catalogue_db, "900001")
    assert [(r["side"], r["matrix_raw"], r["side_uncertain"]) for r in rows] == [
        ("A", "XY 1", True), ("B", "XY 2", True)]

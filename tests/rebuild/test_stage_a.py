import json
from contextlib import contextmanager

import pytest

from catalogue.catalog import catalog_normalizer_version
from catalogue.importers import discogs, dnb, sbn, slub
from catalogue.importers.model import MentionData, SourceRecord
from catalogue.labels import default_registry
from catalogue.linking import TITLE_THRESHOLD, title_similarity
from catalogue.matrix import normalize_matrix
from catalogue.matrix_keys import matrix_normalizer_version
from tests.catalogue_helpers import FIXTURES
from tests.rebuild_helpers import IMPORTERS, fixture_sources

from rebuild.db import connect_build, create_build_schema
from rebuild.keys import MENTION_N_SQL, RECORD_KEY_SQL
from rebuild.snapshot import snapshot
from rebuild.stage_a import TABLES, create_deferred_indexes, run_stage_a
from rebuild.stage_b_recordings import run_recordings

MATRIX_KEY_SQL = (
    f"select {RECORD_KEY_SQL} || '#' || {MENTION_N_SQL} mk, rc.matrix_key from mention m"
    " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
    " left join recording rc on rc.id = coalesce(m.own_recording_id, m.recording_id)")


def test_stage_a_writes_the_same_records_mentions_and_credits_as_todays_import(rebuild_url, today_snapshot):
    schema = create_build_schema(rebuild_url, 1)
    counts = run_stage_a(rebuild_url, schema, fixture_sources(), workers=2)
    with connect_build(schema, rebuild_url) as conn:
        build = snapshot(conn)
    assert counts["source_record"] == len(today_snapshot.groups["disc"])
    assert set(build.groups["disc"]) == set(today_snapshot.groups["disc"])
    assert set(build.groups["recording"]) == set(today_snapshot.groups["recording"])
    assert set(build.groups["person"]) == set(today_snapshot.groups["person"])


def test_stage_a_gives_every_mention_todays_matrix_key(rebuild_url, today_reference):
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, fixture_sources(), workers=1)
    with connect_build(schema, rebuild_url) as conn:
        build = {r["mk"]: r["matrix_key"] for r in conn.execute(MATRIX_KEY_SQL)}
    today = today_reference["matrix_keys"]
    assert build == today and any(today.values())


INDEXES_SQL = "select indexname, tablename, indexdef from pg_indexes where schemaname = %s"


def test_stage_a_restores_indexes_constraints_and_the_disc_trigger(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        rows = conn.execute(INDEXES_SQL, (schema,)).fetchall()
        before = {r["indexname"]: r["indexdef"] for r in rows}
        gin = {r["indexname"] for r in rows if r["tablename"] in TABLES and " USING gin " in r["indexdef"]}
    run_stage_a(rebuild_url, schema, fixture_sources(), workers=1)
    with connect_build(schema, rebuild_url) as conn:
        loaded = {r["indexname"] for r in conn.execute(INDEXES_SQL, (schema,))}
        create_deferred_indexes(conn)
        after = {r["indexname"]: r["indexdef"] for r in conn.execute(INDEXES_SQL, (schema,))}
        left = conn.execute("select to_regclass('_deferred_index') t").fetchone()["t"]
        enabled = conn.execute("select tgenabled from pg_trigger where tgname = 'source_record_disc_insert'"
                               " and tgrelid = 'source_record'::regclass").fetchone()["tgenabled"]
        next_disc = conn.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                                 " select id, 'new', '{}', '' from source limit 1 returning disc_id"
                                 ).fetchone()["disc_id"]
        top = conn.execute("select max(id) m from disc").fetchone()["m"]
    assert gin and loaded == set(before) - gin and left is None   # GIN indexes wait for the B steps
    assert after == before and enabled == "O" and next_disc == top


def test_a_record_without_mentions_gets_a_record_and_a_disc(rebuild_url):
    code, record = next((c, r) for c, recs in fixture_sources().items() for r in recs
                        if not IMPORTERS[c].derive(r.payload))
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, {code: [record]}, workers=1)
    with connect_build(schema, rebuild_url) as conn:
        row = conn.execute("select r.disc_id, (select count(*) from mention) n from source_record r").fetchone()
    assert row["disc_id"] is not None and row["n"] == 0


def test_a_second_load_continues_the_ids(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, {"dnb": list(fixture_sources()["dnb"])[:2]}, workers=1)
    with connect_build(schema, rebuild_url) as conn:
        create_deferred_indexes(conn)
        conn.commit()
    run_stage_a(rebuild_url, schema, {"slub": list(fixture_sources()["slub"])[:2]}, workers=1)
    with connect_build(schema, rebuild_url) as conn:
        n = conn.execute("select count(*) n, count(distinct id) d from source_record").fetchone()
        m = conn.execute("select count(*) n, count(distinct id) d from mention").fetchone()
    assert n["n"] == n["d"] == 4 and m["n"] == m["d"]


def test_a_fresh_schema_starts_records_and_mentions_at_one(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, {"dnb": list(fixture_sources()["dnb"])[:1]}, workers=1)
    with connect_build(schema, rebuild_url) as conn:
        assert conn.execute("select min(id) i from source_record").fetchone()["i"] == 1
        assert conn.execute("select min(id) i from mention").fetchone()["i"] == 1


def test_an_importer_override_derives_the_records(rebuild_url):
    from tests.works_helpers import Sides, record
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, {"discogs": [record("s1", "Ave Maria")]}, workers=1,
                importers={"discogs": Sides})
    with connect_build(schema, rebuild_url) as conn:
        assert [r["title"] for r in conn.execute("select title from mention")] == ["Ave Maria"]


def test_an_importer_override_needs_one_worker(rebuild_url):
    from tests.works_helpers import Sides
    schema = create_build_schema(rebuild_url, 1)
    with pytest.raises(ValueError):
        run_stage_a(rebuild_url, schema, {"discogs": []}, workers=2, importers={"discogs": Sides})


def test_a_second_load_reuses_the_recordings_of_the_first(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    run_stage_a(rebuild_url, schema, {"slub": fixture_sources()["slub"]}, workers=1)
    with connect_build(schema, rebuild_url) as conn:
        create_deferred_indexes(conn)
        conn.commit()
    run_stage_a(rebuild_url, schema, {"dnb": fixture_sources()["dnb"]}, workers=1)
    with connect_build(schema, rebuild_url) as conn:
        r = conn.execute("select count(*) n, count(distinct matrix_key) d from recording").fetchone()
    assert r["n"] == r["d"] > 0


# --- derivation rules, checked through stage A (moved from the old import tests, #234) ---------

DNB_FIXTURE_IDS = ["382109805", "382109791", "380620553", "1123240140", "380831171", "38074970X", "380749696",
                    "1031267832", "382175085"]     # the last two: side fixtures of #253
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


@contextmanager
def loaded(url, sources, importers=None, b1=False):
    """Stage A (and B1) on sources in build_1; yields a connection to it."""
    schema = create_build_schema(url, 1)
    run_stage_a(url, schema, sources, workers=1, importers=importers)
    with connect_build(schema, url) as conn:
        if b1:
            run_recordings(conn)
            conn.commit()
        yield conn


def recording_by_key(conn, key):
    return conn.execute("select * from recording where matrix_key = %s", (key,)).fetchone()


def mentions_of(conn, external_id):
    return conn.execute(
        "select m.* from mention m join source_record r on r.id = m.source_record_id"
        " where r.external_id = %s order by m.id", (external_id,)).fetchall()


def record_row(conn, external_id):
    return conn.execute("select * from source_record where external_id = %s", (external_id,)).fetchone()


def test_stage_a_writes_records_mentions_and_copies(rebuild_url):
    with loaded(rebuild_url, {"dnb": dnb.read(FIXTURES)}, b1=True) as conn:
        assert conn.execute("select count(*) n from source_record").fetchone()["n"] == len(DNB_FIXTURE_IDS)
        rec = recording_by_key(conn, "lindstrom|BE|10110|")
        assert rec is not None and (rec["family"], rec["prefix"], rec["number"]) == ("lindstrom", "BE", "10110")
        [m] = [m for m in mentions_of(conn, "382109805") if m["matrix_raw"] == "Be 10110-0"]
        assert m["recording_id"] == rec["id"] and m["link_status"] == "confirmed"
        assert m["normalizer_version"] and m["matrix_uncertain"] is False
        n = conn.execute("select count(*) n from copy c join mention m on m.id = c.mention_id"
                         " join source_record r on r.id = m.source_record_id"
                         " where r.external_id = '382109805'").fetchone()["n"]
    assert n == 2   # one copy per mention


def test_stage_a_reproduction_record_has_no_mention(rebuild_url):
    with loaded(rebuild_url, {"dnb": dnb.read(FIXTURES)}) as conn:
        assert record_row(conn, "1123240140") is not None and mentions_of(conn, "1123240140") == []


def test_stage_a_same_matrix_twice_in_one_record_is_one_mention(rebuild_url):
    record = SourceRecord("synthetic-1", {"mentions": [mention("xBe 377-2"), mention("Be 377")]})
    with loaded(rebuild_url, {"dnb": [record]}, {"dnb": Synthetic}) as conn:
        [m] = mentions_of(conn, "synthetic-1")
    assert (m["matrix_raw"], m["matrix_variants"], m["take"]) == ("xBe 377-2", ["Be 377"], 2)


def test_stage_a_slub_and_dnb_share_a_recording(rebuild_url):
    with loaded(rebuild_url, {"slub": slub.read(FIXTURES), "dnb": dnb.read(FIXTURES)}, b1=True) as conn:
        for idn, item in OVERLAPS:
            [s] = mentions_of(conn, item)
            d = next(m for m in mentions_of(conn, idn) if m["recording_id"] == s["recording_id"])
            assert s["link_status"] == "confirmed"          # SLUB record is older: the anchor
            expected = "confirmed" if title_similarity(d["title"], s["title"]) >= TITLE_THRESHOLD else "candidate"
            assert d["link_status"] == expected


def test_stage_a_discogs_mention_creates_no_copy(rebuild_url):
    with loaded(rebuild_url, {"discogs": discogs.read(FIXTURES)}) as conn:
        assert conn.execute("select count(*) n from mention").fetchone()["n"] > 0
        assert conn.execute("select count(*) n from copy").fetchone()["n"] == 0


def test_stage_a_unparsed_matrix_gets_raw_recording(rebuild_url):
    # Every statement with a matrix number is a recording; a value the rules cannot
    # parse is keyed by its compact raw text. No number at all: no recording.
    assert not normalize_matrix("Homocord", "T. M 52462").number
    record = SourceRecord("synthetic-1", {"mentions": [
        mention(""), mention("-"), mention("   "), mention("T. M 52462", label="Homocord")]})
    with loaded(rebuild_url, {"dnb": [record]}, {"dnb": Synthetic}) as conn:
        ms = mentions_of(conn, "synthetic-1")
        assert len(ms) == 4
        assert all(r["recording_id"] is None for r in ms[:3])
        rec = conn.execute("select * from recording where id = %s", (ms[3]["recording_id"],)).fetchone()
    assert rec["matrix_key"] == "label:21|raw:TM52462" and rec["number"] == ""
    assert ms[3]["matrix_uncertain"]


class SyntheticDiscogs(Synthetic):
    SOURCE_CODE = "discogs"


def test_stage_a_same_unparsed_matrix_from_two_sources_shares_recording(rebuild_url):
    sources = {"dnb": [SourceRecord("h1", {"mentions": [
                   mention("T. M 52462", label="Homocord", title="Kaiser-Friedrich-Marsch")]})],
               "discogs": [SourceRecord("d1", {"mentions": [
                   mention("T.M.52462", label="Homocord", title="Kaiser-Friedrich-Marsch")]})]}
    with loaded(rebuild_url, sources, {"dnb": Synthetic, "discogs": SyntheticDiscogs}) as conn:
        a, b = mentions_of(conn, "h1")[0], mentions_of(conn, "d1")[0]
    assert a["recording_id"] is not None and a["recording_id"] == b["recording_id"]


def test_stage_a_stores_the_payload_unchanged(rebuild_url):
    records = list(dnb.read(FIXTURES))
    with loaded(rebuild_url, {"dnb": records}) as conn:
        row = record_row(conn, "382109805")
    original = next(r.payload for r in records if r.external_id == "382109805")
    assert json.dumps(row["payload"], sort_keys=True) == json.dumps(original, sort_keys=True)


def test_stage_a_fills_the_role_columns(rebuild_url):
    with loaded(rebuild_url, {"slub": slub.read(FIXTURES)}) as conn:
        row = conn.execute("select role_category, role_term from mention_person"
                           " where role = 'Interpret, Tenor' limit 1").fetchone()
    assert (row["role_category"], row["role_term"]) == ("vocal", "tenor")


def test_stage_a_gives_a_new_record_a_disc_and_a_title(rebuild_url):
    records = list(discogs.read(FIXTURES))
    with loaded(rebuild_url, {"discogs": records}) as conn:
        row = record_row(conn, "372679")
    rec = next(r for r in records if r.external_id == "372679")
    assert row["disc_id"] is not None
    assert row["title"] == rec.payload["title"]


def test_stage_a_importer_without_record_title_leaves_title_empty(rebuild_url):
    with loaded(rebuild_url, {"dnb": [SourceRecord("synthetic-t", {"mentions": [mention("")]})]},
                {"dnb": Synthetic}) as conn:
        row = record_row(conn, "synthetic-t")
    assert row["disc_id"] is not None and row["title"] is None


def _issues(conn, external_id):
    return [dict(r) for r in conn.execute(
        "select i.position, i.label_raw, i.catalog_raw, i.label_id, i.catalog_key, i.catalog_body, i.kind,"
        " i.uncertain, i.normalizer_version, r.issues_version from record_issue i"
        " join source_record r on r.id = i.source_record_id where r.external_id = %s order by i.position",
        (external_id,))]


def test_stage_a_writes_issue_rows(rebuild_url):
    version = catalog_normalizer_version(default_registry())
    with loaded(rebuild_url, {"dnb": dnb.read(FIXTURES)}) as conn:
        rows = _issues(conn, "380831171")
        missing = conn.execute("select count(*) n from source_record where issues_version is distinct from %s",
                               (version,)).fetchone()["n"]
    assert [(r["label_raw"], r["catalog_raw"]) for r in rows] == [("Parlophon (LC 0020)", "R 20143"),
                                                                  ("Parlophone", None)]
    assert rows[0]["label_id"] == 4 and rows[0]["catalog_key"] == "label:4|R|20143|"
    assert rows[0]["catalog_body"] == "R|20143|"
    assert rows[1]["catalog_key"] is None
    assert {r["normalizer_version"] for r in rows} == {version}
    assert missing == 0


def test_stage_a_placeholder_label_row_has_no_key(rebuild_url):
    rec = SourceRecord("ph-1", {"mentions": [dict(mention("Be 1"), label="ZZ [Label unbekannt] (LC 0758)",
                                                  catalog_no="1234")]})
    with loaded(rebuild_url, {"dnb": [rec]}, {"dnb": Synthetic}) as conn:
        rows = _issues(conn, "ph-1")
    assert [(r["label_raw"], r["catalog_raw"], r["catalog_key"]) for r in rows] == [
        ("ZZ [Label unbekannt] (LC 0758)", "1234", None)]


def test_stage_a_registry_label_spellings_share_one_recording(rebuild_url):
    # Issue #104: the label registry decides the key scope, not the label text.
    records = [SourceRecord("v1", {"mentions": [mention("EV 87044", label="Victor (LC 0038)")]}),
               SourceRecord("v2", {"mentions": [dict(mention("EV 87044", label="Victor"), discogs_label_id=61808)]})]
    with loaded(rebuild_url, {"dnb": records}, {"dnb": Synthetic}) as conn:
        [a], [b] = mentions_of(conn, "v1"), mentions_of(conn, "v2")
        key = recording_by_key(conn, "label:14|EV|87044|")
    assert a["recording_id"] == b["recording_id"] == key["id"]
    assert a["normalizer_version"] == matrix_normalizer_version(default_registry())


def test_stage_a_catalogue_number_value_gets_no_recording(rebuild_url):
    rec = SourceRecord("b1", {"mentions": [dict(mention("3196-B", label="Brunswick"), catalog_no="3196")]})
    with loaded(rebuild_url, {"dnb": [rec]}, {"dnb": Synthetic}) as conn:
        [m] = mentions_of(conn, "b1")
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


def test_stage_a_discogs_release_without_matrix_gives_two_side_mentions(rebuild_url):
    with loaded(rebuild_url, {"discogs": [SourceRecord("900001", _discogs_release([]))]}) as conn:
        rows = _side_rows(conn, "900001")
    assert [(r["side"], r["matrix_raw"], r["title"], r["side_uncertain"]) for r in rows] == [
        ("A", "", "One", False), ("B", "", "Two", False)]


def test_stage_a_stores_side_uncertain(rebuild_url):
    ids = [{"type": "Matrix / Runout", "desc": "", "value": "XY 1"},
           {"type": "Matrix / Runout", "desc": "", "value": "XY 2"}]
    with loaded(rebuild_url, {"discogs": [SourceRecord("900001", _discogs_release(ids))]}) as conn:
        rows = _side_rows(conn, "900001")
    assert [(r["side"], r["matrix_raw"], r["side_uncertain"]) for r in rows] == [
        ("A", "XY 1", True), ("B", "XY 2", True)]


def test_stage_a_duplicate_external_id_counts_once(rebuild_url):
    rec = SourceRecord("a", {"mentions": [mention("Be 100")]})
    with loaded(rebuild_url, {"dnb": [rec, rec]}, {"dnb": Synthetic}) as conn:
        assert conn.execute("select count(*) n from source_record").fetchone()["n"] == 1


def test_stage_a_same_unparseable_value_twice_in_one_record(rebuild_url):
    # Real case: DNB record with "H-2-58065" twice in 028 (no key, so no key merge).
    rec = SourceRecord("x", {"mentions": [mention("H-2-58065"), mention("H-2-58065")]})
    with loaded(rebuild_url, {"dnb": [rec]}, {"dnb": Synthetic}) as conn:
        assert [m["matrix_raw"] for m in mentions_of(conn, "x")] == ["H-2-58065"]


def test_stage_a_loads_sbn(rebuild_url):
    with loaded(rebuild_url, {"sbn": sbn.read(FIXTURES)}) as conn:
        n = conn.execute("select count(*) n from source_record").fetchone()["n"]
        rows = conn.execute(
            "select m.matrix_raw, c.institution from mention m join source_record r on r.id = m.source_record_id"
            " join source s on s.id = r.source_id left join copy c on c.mention_id = m.id"
            " where s.code = 'sbn' and r.external_id = %s order by m.matrix_raw",
            ("IT\\ICCU\\DDS\\1855683",)).fetchall()
    assert n == 18      # 9, plus the 5 side fixtures of #253 and the 4 album discs of #352
    assert [(r["matrix_raw"], r["institution"]) for r in rows] == [
        ("E 362..", "Istituto Centrale per i Beni Sonori ed Audiovisivi"),
        ("E 36253", "Istituto Centrale per i Beni Sonori ed Audiovisivi")]

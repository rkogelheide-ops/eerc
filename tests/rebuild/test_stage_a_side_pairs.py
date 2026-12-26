# Stage A2 (#278): BnF and SBN entries whose matrices and titles are paired the wrong way round.

import json

import pytest
from tests.rebuild_helpers import build_through

from catalogue.importers import sbn
from rebuild.db import connect_build
from rebuild.stage_a_side_pairs import run_side_pairs
from tests.catalogue_helpers import pick
from tests.rebuild.conftest import empty_rebuild_url

FIRST, SECOND = 990001, 990002       # the recordings of the planted matrices
FIELDS = "id, matrix_raw, take, recording_id, title, side, side_raw, side_uncertain"


@pytest.fixture(scope="module")
def built():
    """The fixtures after stage A, built once: every test rolls its own rows back."""
    url = empty_rebuild_url()
    schema = build_through(url, "a")
    with connect_build(schema, url) as conn:
        run_side_pairs(conn)                     # the fixtures' own pairs are done
        for n in (FIRST, SECOND):
            conn.execute("insert into recording (id, matrix_key, family, number) values (%s, %s, 'generic', %s)",
                         (n, f"t278|{n}", str(n)))
        conn.commit()
        yield conn


@pytest.fixture
def conn(built):
    yield built
    built.rollback()


def _entry(conn, code, external_id, sides, payload=None):
    """One record; sides: (matrix, recording, title, side, [(name, role category)]); -> mention ids."""
    disc = conn.execute("insert into disc default values returning id").fetchone()["id"]
    record = conn.execute(
        "insert into source_record (source_id, external_id, payload, payload_hash, disc_id)"
        " select id, %s, %s, 'x', %s from source where code = %s returning id",
        (external_id, json.dumps(payload or {}), disc, code)).fetchone()["id"]
    ids = []
    for take, (matrix, recording, title, side, names) in enumerate(sides, 1):
        ids.append(conn.execute(
            "insert into mention (source_record_id, matrix_raw, normalizer_version, recording_id, title, side, side_raw,"
            " side_uncertain, take) values (%s, %s, 'test', %s, %s, %s, %s, %s, %s) returning id",
            (record, matrix, recording, title, side, f"raw {side}", side == "B", take)).fetchone()["id"])
        for position, (name, category) in enumerate(names):
            conn.execute("insert into mention_person (mention_id, position, name_as_credited, role_category)"
                         " values (%s, %s, %s, %s)", (ids[-1], position, name, category))
    return ids


def _pair(conn, code="bnf", first=FIRST, second=SECOND, payload=None, titles=("Conga Brava", "Ko-Ko")):
    return _entry(conn, code, "t278-pair", [
        ("M1", first, titles[0], "A", [("Leschetizky, Theodor", "performer")]),
        ("M2", second, titles[1], "B", [("Grieg, Edvard", "composer"), ("Grieg, Edvard", "performer")])], payload)


def _rows(conn, ids):
    return [tuple(r.values()) for r in
            conn.execute(f"select {FIELDS} from mention where id = any(%s) order by id", (ids,))]


def _names(conn, mention):
    return [(r["position"], r["name_as_credited"], r["role_category"]) for r in conn.execute(
        "select * from mention_person where mention_id = %s order by position", (mention,))]


def _swapped(counts):
    return counts["swapped_titles"], counts["swapped_names"]


def test_titles_of_another_source_exchange_the_pair(conn):
    ids = _pair(conn)
    _entry(conn, "dnb", "t278-1", [("M1", FIRST, "Ko-ko : Foxtrot", None, [])])
    _entry(conn, "discogs", "t278-2", [("M2", SECOND, "Conga Brava", "A", [])])
    counts = run_side_pairs(conn)
    assert _swapped(counts) == (1, 0)
    assert _rows(conn, ids) == [(ids[0], "M1", 1, FIRST, "Ko-Ko", "B", "raw B", True),
                                (ids[1], "M2", 2, SECOND, "Conga Brava", "A", "raw A", False)]
    assert _names(conn, ids[0]) == [(0, "Grieg, Edvard", "composer"), (1, "Grieg, Edvard", "performer")]
    assert _names(conn, ids[1]) == [(0, "Leschetizky, Theodor", "performer")]
    again = run_side_pairs(conn)
    assert _swapped(again) == (0, 0) and again["kept"] == counts["kept"] + 1
    assert _rows(conn, ids)[0][4] == "Ko-Ko"


def test_dnb_names_exchange_the_pair_where_titles_do_not_decide(conn):    # PO 70
    ids = _pair(conn, titles=("Les deux alouettes", "Edvard Grieg par lui même dans Norvegian march"))
    _entry(conn, "dnb", "t278-1", [("M1", FIRST, "Norwegischer Brautzug", None, [("Grieg, Edvard", "instrumental")])])
    assert _swapped(run_side_pairs(conn)) == (0, 1)
    assert [r[4] for r in _rows(conn, ids)] == ["Edvard Grieg par lui même dans Norvegian march", "Les deux alouettes"]
    assert _swapped(run_side_pairs(conn)) == (0, 0)


def test_discogs_names_are_no_evidence(conn):
    _pair(conn)
    _entry(conn, "discogs", "t278-1", [("M1", FIRST, "Norwegischer Brautzug", None, [("Grieg, Edvard", "performer")])])
    assert _swapped(run_side_pairs(conn)) == (0, 0)


@pytest.mark.parametrize("code", ["bnf", "sbn"])
def test_bnf_and_sbn_are_no_evidence(conn, code):
    ids = _pair(conn)
    before = _rows(conn, ids)
    _entry(conn, code, "t278-1", [("M1", FIRST, "Ko-Ko", None, [("Grieg, Edvard", "performer")])])
    assert _swapped(run_side_pairs(conn)) == (0, 0) and _rows(conn, ids) == before


def test_a_title_of_both_sides_is_no_evidence(conn):
    _pair(conn)
    _entry(conn, "discogs", "t278-1", [("M1", FIRST, "Ko-Ko / Ko-Ko", None, [])])
    assert _swapped(run_side_pairs(conn)) == (0, 0)


@pytest.mark.parametrize("second", [FIRST, None])
def test_entries_without_two_recordings_are_left_alone(conn, second):
    ids = _pair(conn, second=second)
    before = _rows(conn, ids)
    _entry(conn, "dnb", "t278-1", [("M1", FIRST, "Ko-Ko", None, [])])
    assert _swapped(run_side_pairs(conn)) == (0, 0) and _rows(conn, ids) == before


@pytest.mark.parametrize("external_id, swapped", [("IT\\ICCU\\DDS\\0024707", 0), ("IT\\ICCU\\DDS\\0531753", 1)])
def test_an_sbn_pairing_stated_by_the_record_stays(conn, external_id, swapped):
    _pair(conn, code="sbn", payload=pick(sbn, external_id))       # the first states its pairing, the second does not
    _entry(conn, "dnb", "t278-1", [("M1", FIRST, "Ko-Ko", None, [])])
    assert _swapped(run_side_pairs(conn)) == (swapped, 0)


def test_alike_titles_are_not_exchanged_by_names_either(conn):       # "Allegro assai" / "Allegro assai vivace"
    ids = _pair(conn, titles=("Allegro assai", "Allegro assai vivace"))
    before = _rows(conn, ids)
    _entry(conn, "dnb", "t278-1", [("M1", FIRST, "Sonate", None, [("Grieg, Edvard", "instrumental")])])
    assert _swapped(run_side_pairs(conn)) == (0, 0) and _rows(conn, ids) == before

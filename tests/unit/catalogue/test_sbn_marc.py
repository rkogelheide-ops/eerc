# SBN UNIMARC records: ISO 2709 parsing and the 78 rpm / cylinder selection rule.
# Fixture: 12 real OPAC SBN records (tests/fixtures/catalogue/sbn/README in the fixtures README).

import pytest

from catalogue.harvest.sbn_marc import (bid, in_scope, is_disc_level2, label_part, labels_of, level, parent_id,
                                        parse_iso2709, side_ids)
from tests.catalogue_helpers import FIXTURES

RECORDS = {bid(r): r for r in parse_iso2709((FIXTURES / "sbn" / "records.mrc").read_bytes())}


def test_parse_reads_all_fixture_records():
    records = parse_iso2709((FIXTURES / "sbn" / "records.mrc").read_bytes())
    assert len(records) == 12
    assert records[0]["cf"]["001"] == "IT\\ICCU\\DDS\\1855683"


def test_parse_keeps_subfields_in_order():
    df = RECORDS["DDS1855683"]["df"]
    assert [f for f in df if f[0] == "071"][0] == ["071", "0", "1", [["a", "58268"], ["c", "Brunswick"]]]
    assert [f for f in df if f[0] == "922"][0][3] == [["p", "1931"], ["q", "16/03"], ["s", "New York"]]


@pytest.mark.parametrize("record_id", ["DDS1855683", "DDS0832434", "LO10917548", "DDS1878063",
                                       "DDS0223378", "DDS0557501", "DDS2072129"])
def test_in_scope_by_code_text_and_cylinder(record_id):
    assert in_scope(RECORDS[record_id])


@pytest.mark.parametrize("record_id", ["SBT0083692", "LIG0496253"])
def test_lp_and_cd_out_of_scope(record_id):
    assert not in_scope(RECORDS[record_id])


def _with_215(text):
    return {"leader": "", "cf": {}, "df": [["215", " ", " ", [["a", text]]]]}


@pytest.mark.parametrize("text, expected", [
    ("1 disco sonoro 78 rpm", True), ("78rpm", True), ("1 disco 78 giri 25 cm", True),
    ("80 rpm", True), ("1 Disco sonoro 78,26 rpm", True), ("1 Cilindro", True),
    ("33 1/3 rpm", False), ("45 rpm", False), ("160 rpm", False), ("1 disco sonoro 30 cm", False),
])
def test_in_scope_text_rule(text, expected):
    assert in_scope(_with_215(text)) is expected


def test_level_bid_side_ids_labels():
    assert level(RECORDS["DDS2072129"]) == "2"
    assert level(RECORDS["DDS1855683"]) == "1"
    assert side_ids(RECORDS["DDS1855683"]) == ["DDS1855684", "DDS1855685"]
    assert "Brunswick" in labels_of(RECORDS["DDS1855683"])


def test_parent_id_of_side_record():
    assert parent_id(RECORDS["DDS2072129"]) == "DDS2072128"
    assert parent_id(RECORDS["DDS1855683"]) is None


def test_labels_of_ignores_matrix_field_c():
    # 071 ind1 1 $c sometimes holds the side title (seen on Homocord H67213 "Rimpianto").
    record = {"leader": "", "cf": {}, "df": [
        ["071", "0", "1", [["a", "A6114"], ["c", "Electro Homocord"]]],
        ["071", "1", "1", [["a", "H67213"], ["c", "Rimpianto"]]],
        ["210", " ", " ", [["c", "[Homocord]"]]]]}
    assert labels_of(record) == ["Homocord", "Electro Homocord"]


@pytest.mark.parametrize("text", [
    "disco 1", "Disco 2 - lato A", "Lato B", "lato 2", "disco 3, facciate 5 e 6", "disco 1 (lati 1 e 2)",
    "disco 2, lati 3-4", "disco 2 lati 3 e 4", "parte 2", "Parte 3.", "1. Teil", "disco 4, Monarca, 30 cm",
    "Parte II", "1.a parte"])
def test_label_part_of_pure_set_numbering_is_none(text):
    # Counted in the full harvest (071 ind1 0 $c, 2026-12-13): numbering of a set or a side, no label.
    assert label_part(text) is None


@pytest.mark.parametrize("text, label", [
    ("La Voce del Padrone, disco 2", "La Voce del Padrone"), ("Columbia disco 3", "Columbia"),
    ("Disco Grammofono, disco 1", "Disco Grammofono"), ("Disco Grammofono", "Disco Grammofono"),
    ("Disco La Cigale", "Disco La Cigale"), ("Columbia Double-Face Record", "Columbia Double-Face Record")])
def test_label_part_strips_trailing_set_numbering(text, label):
    assert label_part(text) == label


def test_labels_of_leaves_out_side_numbering():
    record = {"leader": "", "cf": {}, "df": [["210", " ", " ", [["c", "Cetra"]]],
                                             ["071", "0", "1", [["a", "1"], ["c", "Disco 1 - lato A"]]],
                                             ["071", "0", "1", [["a", "2"], ["c", "Cetra, disco 2"]]]]}
    assert labels_of(record) == ["Cetra"]


@pytest.mark.parametrize("leader, expected", [
    ("01238njm2 22002653i 4500", True),     # disc of an album set
    ("01598nim2 2200349 i 4500", True),
    ("01704nja2 22002411i 4500", False),    # side record
    ("01238njm1 22002653i 4500", False),    # level 1 and 0 are discs, but not "level-2 discs"
    ("01238njm0 22002653i 4500", False),
    ("", False),
])
def test_level2_disc_is_njm2_not_nja2(leader, expected):
    assert is_disc_level2({"leader": leader, "cf": {}, "df": []}) is expected

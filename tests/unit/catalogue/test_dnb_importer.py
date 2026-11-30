# DNB importer (MARC 21 records of the Deutsches Musikarchiv).

import json

from catalogue.importers import dnb
from tests.catalogue_helpers import FIXTURES, pick


def fixture(external_id):
    return pick(dnb, external_id)


def test_odeon_parade_side_two():
    ms = dnb.derive(fixture("382109805"))
    assert [m.matrix_raw for m in ms] == ["Be 10110-0", "L Be 10110-5-0"]
    m = ms[0]
    assert (m.label, m.catalog_no, m.title) == ("Odeon (LC 0015)", "O-11756", "Odeon-Parade : II. Teil")
    assert (m.date_text, m.year_from) == ("24.11.1932", 1932)
    assert m.catalog_url == "https://d-nb.info/382109805"
    assert [p.name_as_credited for p in m.persons] == [
        "Berl. Philharm. Orchester, Dirigent Dr. Weißmann. Elisabeth Rethberg, Gregor Piatigorsky, "
        "Karol Szreter, Lotte Lehmenn. Conférence: Paul Nikolaus"]
    assert m.persons[0].role is None and m.persons[0].authority_hints == []
    assert m.copies[0].rism_siglum == "D-LEdm" and m.copies[0].digitised is False


def test_reproduction_creates_no_mention():
    assert dnb.derive(fixture("1123240140")) == []


def test_is_reproduction():
    assert dnb.is_reproduction(fixture("1123240140")) is True
    assert dnb.is_reproduction(fixture("382109805")) is False


def test_read_attaches_reproduction_to_original():
    original = next(r for r in dnb.read(FIXTURES) if r.external_id == "380620553")
    [copy] = dnb.derive(original.payload)[0].copies
    assert copy.digitised and copy.listen_url == "https://nbn-resolving.org/urn:nbn:de:101:1-201701132581"
    assert copy.access_note == dnb.DNB_ACCESS_NOTE


def test_date_falls_back_to_008(tmp_path):
    record = {"leader": "00000njm a2200000 c 4500", "cf": {"001": "1", "008": "070511s1928    gw"},
              "df": [["245", "0", "0", [["a", "T"]]]]}
    [m] = dnb.derive(record)
    assert (m.matrix_raw, m.date_text, m.year_from) == ("", "1928", 1928)


def test_notes_with_years_or_source_words_are_not_performers():
    record = {"leader": "00000njm a2200000 c 4500", "cf": {"001": "1", "008": "070511s19uu    gw"},
              "df": [["245", "0", "0", [["a", "T"], ["c", "Richard Tauber"]]],
                     ["500", " ", " ", [["a", "Matrize laut Etikett"]]],
                     ["500", " ", " ", [["a", "Erschienen 1929"]]],
                     ["500", " ", " ", [["a", "Mit Orchester"]]]]}
    [m] = dnb.derive(record)
    assert [p.name_as_credited for p in m.persons] == ["Richard Tauber", "Mit Orchester"]


def test_read_deduplicates_idn(tmp_path):
    line = (FIXTURES / "dnb_records_full.jsonl").read_text(encoding="utf-8").splitlines()[0]
    (tmp_path / "dnb_records_full.jsonl").write_text(line + "\n" + line + "\n", encoding="utf-8")
    assert len(list(dnb.read(tmp_path))) == 1

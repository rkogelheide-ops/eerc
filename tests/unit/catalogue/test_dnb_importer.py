# DNB importer (MARC 21 records of the Deutsches Musikarchiv).

import json

import pytest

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
    note = ("Berl. Philharm. Orchester, Dirigent Dr. Weißmann. Elisabeth Rethberg, Gregor Piatigorsky, "
            "Karol Szreter, Lotte Lehmenn. Conférence: Paul Nikolaus")
    assert [(p.name_as_credited, p.role_category, p.role_term) for p in m.persons] == [
        ("Berl. Philharm. Orchester", "ensemble", None), ("Weißmann", "conductor", "conductor"),
        ("Elisabeth Rethberg", "performer", None), ("Gregor Piatigorsky", "performer", None),
        ("Karol Szreter", "performer", None), ("Lotte Lehmenn", "performer", None),
        ("Conférence: Paul Nikolaus", "performer", None)]
    assert all(p.source_text == note and p.authority_hints == [] for p in m.persons)
    assert m.persons[1].role == "Dirigent"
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
    # "Mit Orchester" is an attribute (accompaniment), not a performer.
    assert [p.name_as_credited for p in m.persons] == ["Richard Tauber"]
    assert m.persons[0].role_category == "author" and m.persons[0].source_text == "Richard Tauber"


def test_read_deduplicates_idn(tmp_path):
    line = (FIXTURES / "dnb_records_full.jsonl").read_text(encoding="utf-8").splitlines()[0]
    (tmp_path / "dnb_records_full.jsonl").write_text(line + "\n" + line + "\n", encoding="utf-8")
    assert len(list(dnb.read(tmp_path))) == 1


def test_record_title_is_the_mention_title():
    payload = fixture("382109805")
    assert dnb.record_title(payload) == dnb.derive(payload)[0].title is not None


def test_issues_are_every_028_ind1_3():
    from catalogue.importers.model import IssueData
    assert dnb.issues(fixture("380831171")) == [IssueData("Parlophon (LC 0020)", "R 20143"),
                                                IssueData("Parlophone", None)]


def test_reproduction_states_no_issue():
    assert dnb.issues(fixture("1123240140")) == []


# Sides from the partner IDN in 777 (#253)

def _with_partners(own, *partners):
    base = fixture("382109805")
    df = [f for f in base["df"] if f[0] != "777"]
    df += [["777", "0", "8", [["i", "Erscheint mit"], ["w", p]]] for p in partners]
    return {**base, "cf": {**base["cf"], "001": own}, "df": df}


def test_side_from_partner_idn():
    # 382109805 links 382109791 in 777, so it is the higher IDN -> B
    ms = dnb.derive(fixture("382109805"))
    assert {(m.side, m.side_uncertain, m.side_raw) for m in ms} == {("B", True, "777")}


def test_lower_idn_is_side_a():
    ms = dnb.derive(fixture("382109791"))
    assert {(m.side, m.side_uncertain, m.side_raw) for m in ms} == {("A", True, "777")}


def test_no_partner_no_side():
    ms = dnb.derive(fixture("1031267832"))
    assert all((m.side, m.side_uncertain, m.side_raw) == (None, False, None) for m in ms)


def test_chain_record_with_one_partner_gets_a_side():
    # 382175085 -> 382175077 -> 382175093: each record names one partner only
    assert {m.side for m in dnb.derive(fixture("382175085"))} == {"B"}


def test_two_partners_no_side():
    ms = dnb.derive(_with_partners("382109805", "(DE-101)382109791", "(DE-101)382109799"))
    assert all(m.side is None and not m.side_uncertain for m in ms)


@pytest.mark.parametrize("own,other", [("3821098X5", "(DE-101)382109791"), ("382109805", "(DE-588)123"),
                                       ("382109805", "(DE-101)X")])
def test_odd_idns_give_no_side(own, other):
    ms = dnb.derive(_with_partners(own, other))
    assert ms and all(m.side is None and not m.side_uncertain for m in ms)

# BnF importer (UNIMARC records of the BnF audiovisual department). Fixture: synthetic.

from catalogue.importers import bnf
from catalogue.importers.model import PersonCredit
from tests.catalogue_helpers import FIXTURES, pick

ARK1 = "ark:/12148/cb99000001q"
ARK2 = "ark:/12148/cb99000002d"


def fixture(external_id):
    return pick(bnf, external_id)


def test_read_uses_ark_as_external_id():
    assert [r.external_id for r in bnf.read(FIXTURES)] == [ARK1, ARK2]


def test_two_matrix_values_with_label_fallback():
    ms = bnf.derive(fixture(ARK1))
    assert [(m.matrix_raw, m.label, m.catalog_no) for m in ms] == [
        ("Ki 9001-1", "Odéon", "166.901"), ("Ki 9002", "Odéon", "166.901")]


def test_title_date_and_url():
    m = bnf.derive(fixture(ARK1))[0]
    assert m.title == "Chanson inventée / Valse imaginaire"
    assert (m.date_text, m.year_from, m.year_to) == ("[1931]", 1931, 1931)
    assert m.catalog_url == "https://catalogue.bnf.fr/" + ARK1


def test_undated_record_falls_back_to_100():
    [m] = bnf.derive(fixture(ARK2))
    assert (m.date_text, m.year_from, m.year_to) == ("19xx", 1900, 1999)
    assert m.label == "Pathé"


def test_copies_skip_digitised_item_and_use_gallica():
    [c] = bnf.derive(fixture(ARK1))[0].copies
    assert (c.institution, c.rism_siglum, c.shelfmark) == ("Bibliothèque nationale de France", "F-Pn", "D-99001")
    assert c.digitised and c.listen_url == "http://gallica.bnf.fr/ark:/12148/bpt6k9900001x"
    [c2] = bnf.derive(fixture(ARK2))[0].copies
    assert (c2.shelfmark, c2.digitised, c2.listen_url) == ("D-99002", False, None)


def test_person_credits():
    persons = bnf.derive(fixture(ARK1))[0].persons
    assert persons[0] == PersonCredit("Exemple, Jeanne", "721", ["bnf:99000101", "isni:0000000099990001"])
    assert persons[1] == PersonCredit("Modèle, Paul", "250", ["bnf:99000102", "isni:0000000099990002"])
    assert bnf.derive(fixture(ARK2))[0].persons == [PersonCredit("Orchestre imaginaire", "590", ["bnf:99000201"])]


def test_record_without_matrix_gives_one_empty_mention():
    record = {"cf": {"003": "http://catalogue.bnf.fr/ark:/12148/cb1"},
              "df": [["200", "1", " ", [["a", "T"]]]]}
    [m] = bnf.derive(record)
    assert (m.matrix_raw, m.label, m.catalog_no, m.copies) == ("", None, None, [])


def test_record_title_is_the_mention_title():
    assert bnf.record_title(fixture(ARK1)) == "Chanson inventée / Valse imaginaire"


def test_issues_are_every_071_ind1_0():
    from catalogue.importers.model import IssueData
    assert bnf.issues(fixture(ARK1)) == [IssueData("Odéon", "166.901")]

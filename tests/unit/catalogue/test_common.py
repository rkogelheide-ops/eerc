# Shared importer helpers: year ranges and MARC field access.

import pytest

from catalogue.importers.common import marc_fields, parse_year_range, subfields


@pytest.mark.parametrize("text, expected", [
    ("1907", (1907, 1907)), ("[1907]", (1907, 1907)), ("1902-09?", (1902, 1902)),
    ("28.11.1928", (1928, 1928)), ("ca. Januar 1905", (1905, 1905)),
    ("1928-1930", (1928, 1930)), ("[s.d.]", (None, None)), ("", (None, None)), (None, (None, None)),
    ("1906/07", (1906, 1906)), ("[19]50", (1950, 1950)), ("19291009", (1929, 1929)), ("[[ca 1917]]", (1917, 1917)),
    # wider than three calendar years: no year (#221)
    ("19xx", (None, None)), ("19uu", (None, None)), ("192-", (None, None)), ("[194 ?]", (None, None)),
    ("[195]", (None, None)), ("1906-1909", (None, None)), ("1900-1959", (None, None)),
])
def test_parse_year_range(text, expected):
    assert parse_year_range(text) == expected


def test_years_outside_the_recording_era_are_ignored():
    assert parse_year_range("Fon-SNP-B 6250") == (None, None)   # only 1880-1979 count


def test_marc_helpers():
    rec = {"df": [["028", "3", "2", [["b", "Odeon (LC 0015)"], ["a", "O-11756"]]],
                  ["028", "1", "2", [["a", "Be 10110-0"]]]]}
    assert [subfields(f, "a") for f in marc_fields(rec, "028", ind1="1")] == [["Be 10110-0"]]


def test_subfields_are_nfc():
    # DNB and BnF records may use decomposed characters ("e" + combining accent).
    field = ["500", " ", " ", [["a", "Conférence"]]]
    assert subfields(field, "a") == ["Conférence"]

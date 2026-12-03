import json

import pytest

from catalogue.person_names import gnd_names_from_fields, marc_person_name


# --- GND names from the DNB records (MARC person fields) ---------------------

def test_marc_person_name_mirrors_the_gnd_preferred_name():
    # Checked 2026-12-02 against lobid: all 29 GND IDs in the DNB person fields give $a unchanged.
    assert marc_person_name([["a", "Čajkovskij, Pëtr Ilʹič"]]) == "Čajkovskij, Pëtr Ilʹič"
    # Numeration ($b) follows with a space, titles ($c) with a comma: "Friedrich II., Preußen, König".
    assert marc_person_name([["a", "Friedrich"], ["b", "II."], ["c", "Preußen, König"]]) == "Friedrich II., Preußen, König"
    assert marc_person_name([["a", "Johannes"], ["b", "XXIII."], ["c", "Papst"], ["c", "Heiliger"]]) \
        == "Johannes XXIII., Papst, Heiliger"


def test_marc_person_name_drops_the_non_sorting_marks():
    # The DNB marks non-sorting parts with U+0098 ... U+009C; lobid gives "Zeska, Philipp von".
    assert marc_person_name([["a", "Zeska, Philipp \u0098von\u009c"]]) == "Zeska, Philipp von"


def test_marc_person_name_is_composed_like_lobid():
    # The DNB records hold decomposed letters (e + U+0301); lobid answers composed ones (NFC).
    assert marc_person_name([["a", "Mayol, Félix"]]) == "Mayol, Félix"


def test_marc_person_name_without_a_name():
    assert marc_person_name([]) is None
    assert marc_person_name([["a", "  "]]) is None


def test_gnd_names_from_fields_takes_the_most_frequent_spelling():
    rows = [("1", [["a", "Mozart, Wolfgang Amadeus"]], 5),
            ("1", [["a", "Mozart, W. A."]], 2),
            ("1", [["a", "Mozart, W. A."]], 1),
            ("2", [["a", "Beta"]], 1), ("2", [["a", "Alpha"]], 1),   # a tie: alphabetical, so stable
            ("3", [], 4)]
    assert gnd_names_from_fields(rows) == {"1": "Mozart, Wolfgang Amadeus", "2": "Alpha"}

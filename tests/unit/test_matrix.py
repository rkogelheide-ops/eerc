# tests/unit/test_matrix.py - tests for schellack/matrix.py
#
# A matrix number identifies the original recording of a shellac disc.
# Different catalogues write the same matrix differently ("Cc 12009 I",
# "CC_12009-1", "Cc12009-1"). normalize_matrix() splits a raw value into
# its parts (prefix, number, suffix, take) so that equal recordings get
# an equal key, while different recordings stay different.
#
# Most cases below are real values: from the project briefing
# (docs/BRIEFING_schellack-katalog.md, section 7) and from samples of the
# SLUB "Archiv der Stimmen" (via the DDB API) and the DNB catalogue,
# fetched on 2026-11-29.

import pytest

from schellack.matrix import MatrixKey, matrix_family, normalize_matrix


# --- Which rule set ("family") applies to a label ----------------------------
#
# Labels are written in many ways in the sources. Several labels belong to
# the same company and share its numbering conventions, so they share one
# family. Unknown labels fall back to the "generic" family.

@pytest.mark.parametrize(
    "label, family",
    [
        ('Schallplatte "Grammophon"', "gramophone"),
        ('Künstler-Schallplatte "Grammophon"', "gramophone"),
        ('Monarch Record "Gramophone"', "gramophone"),
        ("Deutsche Grammophon Gesellschaft", "gramophone"),
        ("His Master's Voice", "gramophone"),
        ("Electrola", "gramophone"),
        ("Zonophone", "gramophone"),
        ("G&T", "gramophone"),
        ("Fonotipia - Sample Record", "fonotipia"),
        ("Disque Pathé", "pathe"),
        ("Odeon Record", "lindstrom"),
        ("Parlophon", "lindstrom"),
        ("Beka", "lindstrom"),
        ("Columbia Graphophone", "columbia"),
        ("Homokord", "generic"),
        ("", "generic"),
        (None, "generic"),
    ],
)
def test_matrix_family_maps_label_names(label, family):
    assert matrix_family(label) == family


# --- Gramophone family (G&T, HMV, Deutsche Grammophon, Electrola, ...) -------
#
# Acoustic era: number + lower-case letter suffix ("460g", "419 bf").
# The suffix letters encode e.g. the recording engineer, so they are kept
# as written (case included). Upper-case Roman numerals at the end are the
# take ("Cc 12009 I" = take 1).

@pytest.mark.parametrize(
    "raw, prefix, number, suffix, take",
    [
        ("863 x", "", "863", "x", None),
        ("460g", "", "460", "g", None),
        ("810 B", "", "810", "B", None),
        ("3x", "", "3", "x", None),
        ("2370i", "", "2370", "i", None),     # lower-case i: suffix, not take 1
        ("1424bm", "", "1424", "bm", None),
        ("419 bf", "", "419", "bf", None),
        ("Cc 20614", "CC", "20614", "", None),
        ("A 13104", "A", "13104", "", None),
        ("Con280", "CON", "280", "", None),
        ("Cc 12009 I", "CC", "12009", "", 1),
        ("Bb 18665 II", "BB", "18665", "", 2),
        ("503 be I", "", "503", "be", 1),
        ("665brII", "", "665", "br", 2),       # DNB writes it without spaces
        ("413 BT VI", "", "413", "BT", 6),
        ("2 ER 96 II", "2ER", "96", "", 2),
        ("CA_18560-1", "CA", "18560", "", 1),  # CHARM: underscore, take after "-"
    ],
)
def test_gramophone_family(raw, prefix, number, suffix, take):
    key = normalize_matrix("Gramophone", raw)
    assert (key.prefix, key.number, key.suffix, key.take) == (prefix, number, suffix, take)
    assert key.uncertain is False


@pytest.mark.parametrize("raw", ["312½", "312 1/2", "3121/2"])
def test_half_numbers_are_kept_as_part_of_the_number(raw):
    # "½" marks an extra matrix squeezed in between two numbers. Sources
    # write it as "½", " 1/2" or glued on ("11611/2" = 1161½).
    key = normalize_matrix("Gramophone", raw)
    assert key.number == "312½"


@pytest.mark.parametrize("raw, take", [("Cc 1234 XIV", 14), ("Bb 5 XXIII", 23), ("Cc 1234 IX", 9)])
def test_roman_takes_above_ten(raw, take):
    # Found in Discogs data: "XIV" crashed the parser.
    assert normalize_matrix("Gramophone", raw).take == take


def test_invalid_roman_numeral_does_not_crash():
    key = normalize_matrix("Gramophone", "Cc 1234 IIVX")
    assert key.uncertain is True


def test_half_number_with_suffix_and_take():
    key = normalize_matrix("Grammophon", "11611/2BTVI")
    assert (key.number, key.suffix, key.take) == ("1161½", "BT", 6)


def test_equal_matrices_in_different_spellings_get_equal_keys():
    # This is the whole point: SLUB, CHARM and others write the same
    # recording differently, the normalized key must still be equal.
    spellings = ["Cc 12009 I", "CC_12009-1", "Cc12009-1", "cc 12009 I"]
    keys = {normalize_matrix("His Master's Voice", s).key for s in spellings}
    assert len(keys) == 1


def test_different_suffix_letters_stay_different():
    # Throwing suffix letters away would merge different recordings.
    a = normalize_matrix("Gramophone", "1630b")
    b = normalize_matrix("Gramophone", "1630a")
    assert a.key != b.key


def test_take_is_not_part_of_the_key():
    # Two takes of the same matrix are the same recording session; the key
    # groups them, the take stays available as its own field.
    a = normalize_matrix("Gramophone", "Cc 12009 I")
    b = normalize_matrix("Gramophone", "Cc 12009 II")
    assert a.key == b.key
    assert (a.take, b.take) == (1, 2)


# --- Fonotipia ---------------------------------------------------------------
#
# Prefix Ph / XPh / XXPh encodes the disc size (19 / 27 / 30 cm). The case
# of the x varies between sources and carries no meaning.

@pytest.mark.parametrize(
    "raw, prefix, number, size",
    [
        ("xPh 1855", "XPH", "1855", "27cm"),
        ("XPh 2693", "XPH", "2693", "27cm"),
        ("xxPh 3607", "XXPH", "3607", "30cm"),
        ("Ph 120", "PH", "120", "19cm"),
        ("92683", "", "92683", None),
    ],
)
def test_fonotipia(raw, prefix, number, size):
    key = normalize_matrix("Fonotipia", raw)
    assert (key.prefix, key.number, key.size_hint) == (prefix, number, size)
    assert key.uncertain is False


# --- Lindström group (Odeon, Parlophon, Beka) --------------------------------

@pytest.mark.parametrize(
    "raw, prefix, number, take",
    [
        ("xxB 7065", "XXB", "7065", None),
        ("XXB 6490", "XXB", "6490", None),
        ("xB 6068", "XB", "6068", None),
        ("xxB 7624 3", "XXB", "7624", 3),
        ("2-8169", "2", "8169", None),
    ],
)
def test_lindstrom(raw, prefix, number, take):
    key = normalize_matrix("Odeon", raw)
    assert (key.prefix, key.number, key.take) == (prefix, number, take)
    assert key.uncertain is False


# --- Pathé -------------------------------------------------------------------
#
# Number followed by a letter code (GR, RA, WG, J, ...), sometimes a "+"
# and a trailing digit. The meaning of "+" is not researched yet, so it is
# kept in the suffix; a digit after it is treated as the take.

@pytest.mark.parametrize(
    "raw, number, suffix, take",
    [
        ("54974-GR+", "54974", "GR+", None),
        ("55619-GR", "55619", "GR", None),
        ("53105GR+2", "53105", "GR+", 2),
        ("53067-GR", "53067", "GR", None),
        ("30012-WG", "30012", "WG", None),
        ("64053-RA+", "64053", "RA+", None),
        ("65628 RA", "65628", "RA", None),
        ("39363 J", "39363", "J", None),
    ],
)
def test_pathe(raw, number, suffix, take):
    key = normalize_matrix("Disque Pathé", raw)
    assert (key.prefix, key.number, key.suffix, key.take) == ("", number, suffix, take)
    assert key.uncertain is False


def test_pathe_spellings_with_and_without_hyphen_match():
    a = normalize_matrix("Pathé", "65628 RA")
    b = normalize_matrix("Pathé", "65628-RA")
    assert a.key == b.key


# --- Columbia ----------------------------------------------------------------

@pytest.mark.parametrize(
    "raw, prefix, number, take",
    [
        ("W142748", "W", "142748", None),
        ("WAX 3962", "WAX", "3962", None),
        ("WRX 23 1", "WRX", "23", 1),
        ("C-WBX 874", "CWBX", "874", None),
    ],
)
def test_columbia(raw, prefix, number, take):
    key = normalize_matrix("Columbia", raw)
    assert (key.prefix, key.number, key.take) == (prefix, number, take)
    assert key.uncertain is False


# --- Unknown labels and unparseable values -----------------------------------

def test_unknown_label_is_parsed_but_marked_uncertain():
    # No researched rules for this label: best effort, flagged for review.
    key = normalize_matrix("Homokord", "52313 1")
    assert (key.number, key.take) == ("52313", 1)
    assert key.uncertain is True


def test_unparseable_value_keeps_raw_and_is_uncertain():
    key = normalize_matrix("Gramophone", "unbekannt ?")
    assert key.raw == "unbekannt ?"
    assert key.uncertain is True
    assert key.key  # still a usable (if unlikely to match) key


def test_raw_value_is_always_kept():
    key = normalize_matrix("Gramophone", "  Cc 12009 I ")
    assert key.raw == "  Cc 12009 I "


def test_key_contains_family_so_labels_do_not_collide():
    # The same digits under two different companies are different recordings.
    a = normalize_matrix("Gramophone", "1234")
    b = normalize_matrix("Odeon", "1234")
    assert a.key != b.key


@pytest.mark.parametrize(
    "label, a, b",
    [
        # Found in the SLUB/DNB overlap check: the trailing long number was
        # read as a take, so different recordings got the same key.
        ("Eterna", "ET 20-6443", "ET 20 6170"),
        ("Amiga", "40-11421", "40 11422"),
        ("Homocord", "H-2-53043", "H-2-53136"),
        ("Odeon", "W2-21170", "W 2-84614"),
    ],
)
def test_long_trailing_numbers_are_not_takes(label, a, b):
    assert normalize_matrix(label, a).key != normalize_matrix(label, b).key


def test_different_unknown_labels_do_not_collide():
    # Unknown labels share the "generic" rules, but not their numbering:
    # Homokord 1473 and Vox 1473 are different recordings.
    a = normalize_matrix("Homokord", "1473")
    b = normalize_matrix("Vox", "1473")
    assert a.key != b.key


def test_unknown_label_spelling_variants_still_match():
    a = normalize_matrix("Homokord", "1473")
    b = normalize_matrix(" HOMOKORD ", "1473")
    assert a.key == b.key


def test_matrix_key_is_immutable():
    key = normalize_matrix("Gramophone", "460g")
    assert isinstance(key, MatrixKey)
    with pytest.raises(AttributeError):
        key.number = "1"

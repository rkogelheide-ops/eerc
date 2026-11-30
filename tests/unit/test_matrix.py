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
        ("Decca", "decca"),
        ("Decca. The Supreme Record", "decca"),
        ("Rex (Decca)", "decca"),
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
    # Gramophone Co.: "½" is an extra matrix between two numbers.
    key = normalize_matrix("Gramophone", "11611/2bt")
    assert (key.number, key.suffix) == ("1161½", "bt")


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
        ("53105GR+2", "53105", "GR+", None),   # digit after "+" is not a take (no source)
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


def test_pathe_digit_after_plus_is_kept_uninterpreted():
    key = normalize_matrix("Pathé", "53105GR+2")
    assert key.extra == "2"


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


# --- Deutsche Grammophon / Polydor after 1917 --------------------------------
#
# DG left the Gramophone Company in 1917 and numbered on its own: number, a take
# marker ("½" issued take, "-" reserve take; sources conflict on "½"), an engineer
# letter series that also encodes the size, and a studio digit, e.g. "6565 ½ GR 8".
# The number is only unique together with its letter series.
# Source: Bauschke discography and Lehmann League notes, via
# D:/schellack-daten/reports/Matrizennummern Schellack nach Label.md, section 2.3.

@pytest.mark.parametrize(
    "label, raw, number, series, take_raw, extra",
    [
        ("Grammophon", "886 1/2 GS 8", "886", "GS", "½", "8"),
        ("Polydor", "6565 ½ GR 8", "6565", "GR", "½", "8"),
        ("Grammophon", "1863 1/2 BMP", "1863", "BMP", "½", ""),
        ("Polydor", "02103 KK", "02103", "KK", "", ""),        # leading 0 kept (30 cm)
        ("Polydor", "4380BKP", "4380", "BKP", "", ""),
        ("Deutsche Grammophon Gesellschaft", "03921 LSTS", "03921", "LSTS", "", ""),
    ],
)
def test_dg_series_form(label, raw, number, series, take_raw, extra):
    key = normalize_matrix(label, raw)
    assert key.family == "dg"
    assert (key.number, key.suffix, key.take_raw, key.extra) == (number, series, take_raw, extra)
    assert key.take is None
    assert key.uncertain is False


@pytest.mark.parametrize("raw", ["2307 BH I", "1183 2 GS 9", "4765 2 GN", "11611/2BTVI"])
def test_dg_forms_with_unexplained_parts_are_uncertain(raw):
    key = normalize_matrix("Grammophon", raw)
    assert key.family == "dg"
    assert key.uncertain is True


def test_dg_issued_and_reserve_take_share_a_key():
    a = normalize_matrix("Polydor", "6565 ½ GR 8")
    b = normalize_matrix("Polydor", "6565 - GR 8")
    assert a.key == b.key


def test_dg_number_alone_is_not_the_key():
    a = normalize_matrix("Polydor", "886 ½ GS 8")
    b = normalize_matrix("Polydor", "886 ½ GR 8")
    assert a.key != b.key


@pytest.mark.parametrize(
    "label, raw",
    [("Deutsche Grammophon", "1424bm"), ('Schallplatte "Grammophon"', "419 bf"), ("Grammophon", "2139 c")],
)
def test_lower_case_grammophon_forms_stay_gramophone(label, raw):
    assert normalize_matrix(label, raw).family == "gramophone"


# --- Spelling variants (shape analysis 2026-11-30) ---------------------------

@pytest.mark.parametrize(
    "label, raw, prefix, number, take",
    [
        ("Columbia", "WLX.487", "WLX", "487", None),
        ("Columbia", "LX.487-2", "LX", "487", 2),
        ("His Master's Voice", "2EA.15889", "2EA", "15889", None),
        ("Odeon", "Be.8008", "BE", "8008", None),
        ("Odeon", "KI 10.367", "KI", "10367", None),     # dot as thousands separator
        ("Columbia", "(CL 8287)", "CL", "8287", None),
        ("Columbia", "Ⓦ140984", "", "140984", None),      # circled W: Western Electric process mark
        ("His Master's Voice", "Δ 2EA 1301-1", "2EA", "1301", 1),
    ],
)
def test_spelling_variants(label, raw, prefix, number, take):
    key = normalize_matrix(label, raw)
    assert (key.prefix, key.number, key.take) == (prefix, number, take)
    assert key.uncertain is False


def test_dot_and_space_spellings_share_a_key():
    assert normalize_matrix("Columbia", "WLX.487").key == normalize_matrix("Columbia", "WLX 487").key


def test_country_text_is_not_part_of_the_matrix():
    key = normalize_matrix("Telefunken", "16310 Made in Germany")
    assert key.number == "16310"


def test_cataloguer_brackets_are_parsed_but_uncertain():
    key = normalize_matrix("Gramophone", "[c 6034]")
    assert key.number == "6034"
    assert key.uncertain is True


# --- Decca (UK) --------------------------------------------------------------
#
# Philip Stuart, "Decca Classical 1929-2009", chapter "Matrix numbers",
# lists the prefixes of Decca's UK 78rpm matrix series. Values from DNB and
# Discogs, label "Decca". The size is set only where Stuart states it.

@pytest.mark.parametrize(
    "raw, prefix, number, take, size",
    [
        ("DR.5570", "DR", "5570", None, "25cm"),
        ("AR 14217", "AR", "14217", None, "30cm"),
        ("AR 10092-2", "AR", "10092", 2, "30cm"),
        ("GB.4984", "GB", "4984", None, "25cm"),
        ("MB.943", "MB", "943", None, "25cm"),
        ("SAR 525", "SAR", "525", None, "30cm"),
        ("TB 1708-2", "TB", "1708", 2, None),
        ("DTB.3451", "DTB", "3451", None, None),
        ("MRB 1268", "MRB", "1268", None, None),
    ],
)
def test_decca_uk_series(raw, prefix, number, take, size):
    key = normalize_matrix("Decca", raw)
    assert (key.prefix, key.number, key.take, key.size_hint) == (prefix, number, take, size)
    assert key.uncertain is False


@pytest.mark.parametrize(
    "raw",
    [
        "DLA 3005",     # US Decca, Los Angeles: not covered by Stuart
        "73299",        # plain number: US Decca or a catalogue number
        "DRX.22898",    # not in Stuart's list of 78rpm series
        "L 5215",
    ],
)
def test_decca_values_outside_stuarts_series_stay_uncertain(raw):
    key = normalize_matrix("Decca", raw)
    assert key.family == "decca"
    assert key.uncertain is True


def test_decca_label_variants_share_a_key():
    a = normalize_matrix("Decca", "DR 5570")
    b = normalize_matrix("Decca. The Supreme Record", "DR.5570")
    assert a.key == b.key


def test_normalizer_version_is_exposed():
    from schellack.matrix import NORMALIZER_VERSION
    assert NORMALIZER_VERSION == "3"

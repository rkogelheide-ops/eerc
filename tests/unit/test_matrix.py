# tests/unit/test_matrix.py - tests for catalogue/matrix.py
#
# A matrix number identifies the original recording of a shellac disc.
# Different catalogues write the same matrix differently ("Cc 12009 I",
# "CC_12009-1", "Cc12009-1"). normalize_matrix() splits a raw value into
# its parts (prefix, number, suffix, take) so that equal recordings get
# an equal key, while different recordings stay different.
#
# Most cases below are real values: from the project briefing
# (docs/BRIEFING_catalogue.md, section 7) and from samples of the
# SLUB "Archiv der Stimmen" (via the DDB API) and the DNB catalogue,
# fetched on 2026-11-29.

import pytest

from catalogue.matrix import MatrixKey, matrix_family, normalize_matrix, scope_free_key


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
        # the size "x" is not part of the series (see size tests below)
        ("xxB 7065", "B", "7065", None),
        ("XXB 6490", "B", "6490", None),
        ("xB 6068", "B", "6068", None),
        ("xxB 7624 3", "B", "7624", 3),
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
        ("W142748", "", "142748", None),
        ("WAX 3962", "AX", "3962", None),
        ("WRX 23 1", "RX", "23", 1),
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
# D:/catalogue-data/reports/Matrizennummern Schellack nach Label.md, section 2.3.

@pytest.mark.parametrize(
    "label, raw, number, series, take_raw, extra",
    [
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


# "½": Bauschke/Lotz read it as the issued take, the Lehmann League as a second
# take; both imply the same matrix. The data disagree: where "886 ½ GS" and
# "886 GS" meet, titles agree in only 65.0 % of 163 keys (baseline 92.3 %;
# matrix_evidence.py, 2026-11-30), e.g. "1554 ½ BM" Moldau vs "1554 BM"
# Zauberflöte. Literature and data conflict, so "½" stays part of the number
# and the value is uncertain.
@pytest.mark.parametrize(
    "label, raw, number, series, extra",
    [
        ("Grammophon", "886 1/2 GS 8", "886½", "GS", "8"),
        ("Polydor", "6565 ½ GR 8", "6565½", "GR", "8"),
        ("Grammophon", "1863 1/2 BMP", "1863½", "BMP", ""),
    ],
)
def test_dg_half_marker_stays_in_the_number_and_is_uncertain(label, raw, number, series, extra):
    key = normalize_matrix(label, raw)
    assert (key.family, key.number, key.suffix, key.take_raw, key.extra) == ("dg", number, series, "½", extra)
    assert key.uncertain is True


def test_dg_half_marker_does_not_merge_with_the_plain_number():
    assert normalize_matrix("Grammophon", "1554 1/2 BM I").key != normalize_matrix("Grammophon", "1554 BM I").key


def test_dg_number_alone_is_not_the_key():
    a = normalize_matrix("Polydor", "886 GS 8")
    b = normalize_matrix("Polydor", "886 GR 8")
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
        ("Columbia", "WLX.487", "LX", "487", None),      # W = process sign, see Columbia tests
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


# --- Lindström: size x and electrical-process signs --------------------------
#
# Odeon letter series: "x"/"xx"/"xxx" in front is a size code, the number
# sequence is shared (Englund/Lotz master file: xBe 1-3994, then Be 3995 on;
# Zwarg's GHT lists never give one number two x forms). W, £ and P in front
# are electrical-process signs (Englund; Lotz), not part of the series.

@pytest.mark.parametrize(
    "a, b",
    [
        ("xBe 377-2", "Be 377"),
        ("xxB 6928 2", "B 6928"),
        ("WBe.8008", "Be 8008"),
        ("PBe 11590", "Be 11590"),
        ("WXXB 7947", "xxB 7947"),
        ("PxxB.8617", "B 8617"),
        ("£Be 9948", "Be 9948"),
        ("Ⓟ Be 10516", "Be 10516"),
    ],
)
def test_lindstrom_size_and_process_signs_do_not_split_a_matrix(a, b):
    assert normalize_matrix("Odeon", a).key == normalize_matrix("Odeon", b).key


@pytest.mark.parametrize(
    "raw, prefix, process",
    [
        ("WBe.8008", "BE", "W"),
        ("PxxB.8617", "B", "P"),
        ("£Be 9948", "BE", "£"),
        ("Ⓛ Be 9982", "BE", "£"),     # circled L = Lindström system, written £ elsewhere
        ("Be 8916", "BE", ""),
    ],
)
def test_lindstrom_process_sign_is_kept_as_attribute(raw, prefix, process):
    key = normalize_matrix("Odeon", raw)
    assert (key.prefix, key.process) == (prefix, process)


@pytest.mark.parametrize(
    "raw, prefix",
    [
        ("Po 1821", "PO"),     # P = Paris, o = 25 cm: a location series, not a process sign
        ("Wo 658", "WO"),
        ("Pho 6054", "PHO"),
        ("Lb 554", "LB"),      # L can be London or the £ sign: left alone
        ("L-CE 8815-1", "LCE"),
    ],
)
def test_lindstrom_ambiguous_letters_are_not_read_as_process_signs(raw, prefix):
    key = normalize_matrix("Odeon", raw)
    assert (key.prefix, key.process) == (prefix, "")


def test_lindstrom_berlin_series_b_and_be_stay_distinct():
    assert normalize_matrix("Odeon", "Be 6928").key != normalize_matrix("Odeon", "B 6928").key


@pytest.mark.parametrize("raw, take_raw", [("Be 10110-0", "0"), ("Be 10110-00", "00")])
def test_lindstrom_dubbing_and_montage_are_not_a_take_number(raw, take_raw):
    # Englund: "-0" = dubbing, "-00" = montage of several sources.
    key = normalize_matrix("Odeon", raw)
    assert (key.take, key.take_raw) == (None, take_raw)


# --- Empirical rules (matrix_evidence.py, 2026-11-30) ------------------------
#
# Title test: two spellings of one number are merged and the titles compared
# (baseline = identical spellings). Variant test: same Discogs label,
# catalogue number and side with several spellings.

@pytest.mark.parametrize(
    "a, b",
    [("OA.037632", "0A 037632"), ("OEA 18746-1", "0EA 18746"), ("ORA 5590", "0RA 5590")],
)
def test_gramophone_letter_o_before_the_series_is_the_digit_zero(a, b):
    # Literature: 0 is a size digit (WIT, DAHR "0EA7076"). Data: 452 keys,
    # titles agree 96.7 % (baseline 93.1 %).
    ka, kb = normalize_matrix("His Master's Voice", a), normalize_matrix("His Master's Voice", b)
    assert ka.key == kb.key
    assert ka.prefix.startswith("0")


@pytest.mark.parametrize(
    "a, b",
    [("WL 2508", "L 2508"), ("W148108", "148108"), ("WHR 502-1", "HR 502")],
)
def test_columbia_w_process_letter_is_not_part_of_the_series(a, b):
    # Literature: W = Western Electric process (report 2.6). Data: 3,967 keys,
    # titles agree 96.9 % (baseline 90.5 %); W varies on one pressing.
    ka, kb = normalize_matrix("Columbia", a), normalize_matrix("Columbia", b)
    assert ka.key == kb.key
    assert ka.process == "W"


def test_columbia_w_and_c_series_stay_distinct():
    # WAX vs CAX: titles agree in only 58.7 % of 46 keys (control 28.8 %).
    assert normalize_matrix("Columbia", "WAX 4335").key != normalize_matrix("Columbia", "CAX 4335").key


@pytest.mark.parametrize(
    "a, b",
    [("WL 5215", "L 5215"), ("W73299A 0", "73299"), ("66074B", "66074")],
)
def test_decca_outside_uk_series_w_and_trailing_letter_are_not_identity(a, b):
    # Empirical: W missing 797 keys, 98.7 % (baseline 96.9 %); one trailing
    # letter 5,793 keys, 99.3 % (baseline 97.6 %). DAHR (snippet only) calls
    # the US Decca letter a take.
    ka, kb = normalize_matrix("Decca", a), normalize_matrix("Decca", b)
    assert ka.key == kb.key
    assert ka.uncertain is True


def test_decca_uk_series_keep_their_suffix_rules():
    assert normalize_matrix("Decca", "GB 4984 A").suffix == "A"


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
    from catalogue.matrix import NORMALIZER_VERSION
    assert NORMALIZER_VERSION == "8"


# --- Unparsed values: compact raw key, recording only with a digit ------------

def test_raw_key_ignores_spaces_and_dots():
    a = normalize_matrix("Homocord", "T. M 52462")
    b = normalize_matrix("Homocord", "T.M.52462")
    assert not a.number
    assert a.key == b.key == "generic:homocord|raw:TM52462"


def test_raw_key_keeps_label_scope():
    assert normalize_matrix("Homocord", "T. M 52462").key != normalize_matrix("Kristall", "T. M 52462").key


@pytest.mark.parametrize("raw, linkable", [
    ("Be 7123", True), ("T. M 52462", True), ("", False), ("-", False), ("   ", False), ("A / B", False)])
def test_linkable(raw, linkable):
    assert normalize_matrix("Homocord" if raw != "Be 7123" else "Odeon", raw).linkable is linkable


@pytest.mark.parametrize("raw", ["LX2[...]", "LX2 …", "286??", "28?6"])
def test_partial_values_get_no_recording(raw):
    # Elided or guessed values are not matrix numbers: "LX2[...]" would join unrelated sides.
    assert normalize_matrix("Columbia", raw).linkable is False


@pytest.mark.parametrize(
    "matrix_key, expected",
    [
        ("lindstrom|KI|1067|", "KI|1067|"),
        ("generic:odéon parlophon|KI|1067|", "KI|1067|"),
        ("decca|raw:SideABSWS551", None),
        ("no-scope", None),
        (None, None),
        ("", None),
    ],
)
def test_scope_free_key(matrix_key, expected):
    # The disc merge and the disc page compare sides on the key without the label scope.
    assert scope_free_key(matrix_key) == expected


def test_lindstrom_take_and_dubbing():
    k = normalize_matrix("Odeon", "XXB 6993-4-0")
    assert (k.key, k.take, k.take_raw, k.uncertain) == ("lindstrom|B|6993|", 4, "4-0", False)


def test_lindstrom_take_and_dubbing_letter_o_glued():
    k = normalize_matrix("Odeon", "XXB6995-3-O")
    assert (k.key, k.take, k.take_raw) == ("lindstrom|B|6995|", 3, "3-0")


def test_lindstrom_dubbing_alone_unchanged():
    k = normalize_matrix("Odeon", "Be 100-0")
    assert (k.key, k.take) == ("lindstrom|BE|100|", None)


# --- Gramophone: take followed by the letter A (#131, gate row 11/18) ----------------

@pytest.mark.parametrize("raw", ["Cc 12849-IIIA", "Cc 12849-3A", "Cc 12849-III", "Cc 12849-3"])
def test_hmv_take_with_letter_a_is_the_take(raw):
    k = normalize_matrix("His Master's Voice", raw)
    assert k.key == "gramophone|CC|12849|" and k.take == 3


def test_hmv_take_letter_is_kept_in_take_raw():
    assert normalize_matrix("His Master's Voice", "OEA 18196-1A").take_raw == "1A"
    assert normalize_matrix("His Master's Voice", "OEA 18196-1A").key == normalize_matrix("His Master's Voice", "OEA 18196-1").key


def test_take_letter_rule_only_in_the_gramophone_family():
    assert normalize_matrix("Victor", "BVE 37850-2A").key != normalize_matrix("Victor", "BVE 37850-2").key

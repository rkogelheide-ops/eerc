# Catalogue-number normaliser, general rules (values from the spec's findings).

import pytest

from catalogue.catalog import (CATALOG_RULES_VERSION, CatalogKey, catalog_normalizer_version, is_gramophone_catalog_shape,
                               normalize_catalog)
from catalogue.labels import LabelMatch, parse_registry

L = LabelMatch(7, None, None, "label:7")
HEADER = b"id,name,family,parent_id,dnb_label_code,discogs_ids,wikidata,aliases\n"


def parts(k: CatalogKey):
    return (k.series, k.number, k.suffix, k.qualifier, k.kind, k.uncertain)


def one(raw: str, label: LabelMatch = L) -> CatalogKey:
    keys = normalize_catalog(label, raw)
    assert len(keys) == 1, keys
    return keys[0]


@pytest.mark.parametrize("raw, expected", [
    ("E. G. 1133", ("EG", "1133", "", "", "disc", False)),
    ("EG 1133", ("EG", "1133", "", "", "disc", False)),
    ("E.G.1169", ("EG", "1169", "", "", "disc", False)),
    ("D.B.2409", ("DB", "2409", "", "", "disc", False)),
    ("Sp.B 41807", ("SPB", "41807", "", "", "disc", False)),
    ("170.076", ("", "170076", "", "", "disc", False)),
    ("48 687", ("", "48687", "", "", "disc", False)),
    ("X. 2.620", ("X", "2620", "", "", "disc", False)),
    ("O-31412", ("O", "31412", "", "", "disc", False)),
    ("O 11998", ("O", "11998", "", "", "disc", False)),
    ("O - 7234", ("O", "7234", "", "", "disc", False)),
    ("19714 (2m)", ("", "19714", "", "2m", "disc", False)),
    ("T 40576 (2)", ("T", "40576", "", "2", "disc", False)),
    ("052308", ("", "052308", "", "", "disc", False)),
    ("14042-F", ("", "14042", "F", "", "disc", False)),
    ("8789 V", ("", "8789", "V", "", "disc", False)),
    ("[1234]", ("", "1234", "", "", "disc", True)),
])
def test_general_rules(raw, expected):
    assert parts(one(raw)) == expected


def test_spelling_variants_give_one_key():
    assert one("E. G. 1133").key == one("EG 1133").key == "label:7|EG|1133|"
    assert one("E. G. 1133").body == "EG|1133|"


def test_leading_zero_is_kept():
    assert one("052308").key != one("52308").key


def test_side_numbers_give_two_keys():
    keys = normalize_catalog(L, "111495/111496")
    assert [(k.number, k.kind, k.uncertain) for k in keys] == [("111495", "side", False), ("111496", "side", False)]


def test_unequal_slash_is_one_uncertain_raw_key():
    k = one("1234/56")
    assert (k.number, k.uncertain, k.kind) == ("", True, "disc")
    assert k.key == "label:7|raw:1234/56"


@pytest.mark.parametrize("raw", ["G.C.-3-12140", "GC-2-42676 x", "2-042065"])
def test_unresearched_shapes_fall_back_to_raw(raw):
    k = one(raw)
    assert k.number == "" and k.uncertain and k.body.startswith("raw:")


@pytest.mark.parametrize("raw", ["none", "o. Nr.", "-", "[ohne Nummer]", "", "   ", None])
def test_placeholder_numbers_give_no_key(raw):
    assert normalize_catalog(L, raw) == []


def test_placeholder_label_gives_no_key():
    assert normalize_catalog(LabelMatch(None, None, None, None), "1234") == []


def test_generic_scope():
    k = one("1099", LabelMatch(None, None, None, "generic:typic"))
    assert (k.key, k.uncertain) == ("generic:typic||1099|", False)


def test_raw_value_is_kept():
    assert one("E. G. 1133").raw == "E. G. 1133"


def test_version_follows_the_registry():
    a = parse_registry(HEADER + b"1,Victor,,,,,,\n")
    b = parse_registry(HEADER + b"1,Victor,,,,,,victor records\n")
    assert catalog_normalizer_version(a) != catalog_normalizer_version(b)
    assert catalog_normalizer_version(a).startswith(CATALOG_RULES_VERSION + ".")


# Family rules: Gramophone (#186, spec 2026-12-20-keys-gramophone-design.md)

G = LabelMatch(7, "gramophone", None, "label:7")
ODEON = LabelMatch(3, "lindstrom", None, "label:3")


@pytest.mark.parametrize("raw, expected", [
    ("GC-52332", ("", "52332", "", "", "disc", False)),
    ("G. C. - 52332", ("", "52332", "", "", "disc", False)),
    ("G.C.-3-12140", ("", "3-12140", "", "", "disc", False)),
    ("GC 2-32607", ("", "2-32607", "", "", "disc", False)),
    ("2 - 52696", ("", "2-52696", "", "", "disc", False)),
    ("GC-2-42676 x", ("", "2-42676", "x", "", "disc", False)),
    ("X-2-22247", ("X", "2-22247", "", "", "disc", False)),
    ("X 2-20513", ("X", "2-20513", "", "", "disc", False)),
    ("7-250504", ("", "7-250504", "", "", "disc", False)),
    ("32-4824", ("", "32-4824", "", "", "disc", False)),
    ("GC 232595", ("", "2-32595", "", "", "disc", False)),
])
def test_gramophone_family_numbers(raw, expected):
    assert parts(one(raw, G)) == expected


def test_gramophone_spellings_give_one_key():
    assert one("GC-52332", G).key == one("52332", G).key
    assert one("G.C.-2-52696", G).key == one("2-52696", G).key
    assert one("GC 342092", G).key == one("GC-3-42092", G).key


def test_gramophone_leading_zero_is_kept():
    assert one("2-042065", G).key != one("2-42065", G).key
    assert one("GC 052332", G).key != one("GC 2-52332", G).key


def test_gramophone_rule_does_not_apply_outside_the_family():
    assert one("GC-52332", ODEON).series == "GC"
    assert one("2-32607", L).number == ""      # family-less label: raw fallback as before


def test_gramophone_catalog_shape():
    assert is_gramophone_catalog_shape("4-32247") and is_gramophone_catalog_shape("GC-2-52696")
    assert is_gramophone_catalog_shape("32-1235") and is_gramophone_catalog_shape("G.C.-9-13979")
    assert not is_gramophone_catalog_shape("12849-3") and not is_gramophone_catalog_shape("Cc 12849-3")
    assert not is_gramophone_catalog_shape("2181h") and not is_gramophone_catalog_shape("30")


# G&T under Gramophone (#184): the scope of the key, not the label.

from catalogue.labels import default_registry   # noqa: E402

REG = default_registry()


@pytest.mark.parametrize("label", ["G&T", "The Gramophone And Typewriter Ltd.", "Gramophone and Typewriter Limited (London)"])
def test_gt_keys_share_gramophone_scope(label):
    assert one("G.C. 52410", REG.resolve(label)).key == one("GC 52410", REG.resolve("Gramophone")).key


def test_other_unregistered_labels_keep_their_scope():
    assert one("52410", REG.resolve("Gramophone Eagle Record")).key.startswith("generic:gramophone eagle|")


def test_gramophone_glued_suffix_is_read_like_the_matrix_field_shape():
    # A matrix-field value "4-32247b" is a catalogue number (is_gramophone_catalog_shape); it must
    # parse, else it would be lost both as matrix and as joinable number.
    assert is_gramophone_catalog_shape("4-32247b")
    assert parts(one("4-32247b", G)) == ("", "4-32247", "b", "", "disc", False)

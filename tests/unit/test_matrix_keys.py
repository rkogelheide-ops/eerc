# Matrix keys with context (issue #104): the label registry decides the scope,
# the record's own catalogue number is not a matrix, combined run-outs are split.

import pytest

from catalogue.labels import default_registry
from catalogue.matrix_keys import derive_key, is_catalog_number, matrix_normalizer_version, matrix_scope, split_combined

REGISTRY = default_registry()


def key(raw, label, catalog_no=None, variants=()):
    return derive_key(raw, label=label, catalog_no=catalog_no, match=REGISTRY.resolve(label), variants=variants)


# --- Rule 2: scope from the registry -----------------------------------------------

def test_registry_label_without_family_scopes_by_id():
    a, b = key("EV 87044", "Victor"), key("EV 87044", "victor")
    assert a.key == b.key
    assert a.key.startswith("label:14|")


def test_sublabel_scopes_by_parent():
    assert key("EV 87044", "Victor Red Seal").key == key("EV 87044", "Victor").key


def test_registry_family_applies_family_rules():
    assert key("xxB 6993", "Odeon (LC 0015)").key == "lindstrom|B|6993|"


def test_dnb_label_code_resolves():
    assert key("EV 87044", "Victor (LC 0038)").scope == "label:14"


def test_unknown_label_scope_is_cleaned_name():
    assert key("1234", "Foophon Records").scope == "generic:foophon"


def test_placeholder_label_keeps_raw_scope():
    assert key("1234", "ZZ [Label unbekannt]").scope == "generic:zz [label unbekannt]"


def test_version_includes_registry_digest():
    version = matrix_normalizer_version(REGISTRY)
    assert version.startswith("8.")
    assert version == f"8.{REGISTRY.digest[:8]}"


# --- Rule 1: the record's own catalogue number is not a matrix ----------------------

@pytest.mark.parametrize("value, catalog_no", [
    ("3196-B", "3196"),            # Brunswick run-out: catalogue number + side
    ("24755-A", "24755"),          # RCA Victor
    ("983-B", "983"),              # Showa
    ("10080-B", "10080"),          # Decca
    ("(52063)", "52063"),
    ("7-52002", "G.C.-7-52002"),   # series letters only on the label
    ("87044. 1", "87044"),         # side digit after a separator
])
def test_catalog_number_values(value, catalog_no):
    assert is_catalog_number(value, catalog_no)


@pytest.mark.parametrize("value, catalog_no", [
    ("A 8346", "DA 112"),
    ("511A", "51"),                # catalogue number with fewer than 3 digits never counts
    ("xxB 6993", "O-8613"),
    ("16493B 9956", "16493"),      # more than a side token after the number
    ("D16358B", "16358"),          # prefix letters not confirmed yet
    ("12341", "1234"),             # a glued digit is part of the number, not a side
    ("", "123"),
    ("1234", None),
])
def test_not_catalog_number_values(value, catalog_no):
    assert not is_catalog_number(value, catalog_no)


def test_catno_value_uses_variant():
    k = key("10080-B", "Decca", catalog_no="10080", variants=["L3154A"])
    assert k.raw == "L3154A"
    assert k.key == key("L3154A", "Decca").key


def test_catno_value_without_variant_is_not_linkable():
    k = key("3196-B", "Brunswick", catalog_no="3196")
    assert k.not_matrix
    assert k.linkable is False


def test_catno_variant_is_skipped_too():
    k = key("3196-B", "Brunswick", catalog_no="3196", variants=["3196 B"])
    assert k.linkable is False


# --- Rule 3: combined run-outs --------------------------------------------------------

def split(raw, label, catalog_no):
    family, scope = matrix_scope(REGISTRY.resolve(label), label)
    return split_combined(raw, label=label, catalog_no=catalog_no, family=family, scope=scope)


@pytest.mark.parametrize("raw, catalog_no", [
    ("7-52002 GT      A8346", "G.C.-7-52002"),
    ("A8346 7-52002 ▽", "G. C.-7-52002"),
])
def test_combined_gramophone_runout_keys_the_matrix(raw, catalog_no):
    k = key(raw, "Gramophone Concert Record", catalog_no=catalog_no)
    assert k.key == "gramophone|A|8346|"
    assert k.uncertain
    assert k.raw == raw


def test_combined_polydor_runout_keys_the_dg_matrix():
    k = key("48215B     Mechan. Copt. 1938     7903 ½ GR 8     Made in Germany", "Polydor", "48215")
    assert k.scope == "dg"
    assert k.number == "7903½"


def test_catalogue_number_removed_leaves_the_matrix():
    # Starr 16493: "16493B" is catalogue number + side, 9956 the (Gennett) matrix.
    k = key("16493B 9956", "Starr", "16493")
    assert k.number == "9956"
    assert k.uncertain


@pytest.mark.parametrize("raw, label, catalog_no", [
    ("Side A: 7-*52002P A8346 2S8", 'Disque "Gramophone"', "DA-112"),   # leftover "2S8"
    ("A8346 87044", "His Master's Voice", "7-52002"),                     # two numbers
    ("6R 18413A 7 13", "Victor", "18413"),                                # three digit groups
])
def test_ambiguous_combined_values_stay_raw(raw, label, catalog_no):
    assert split(raw, label, catalog_no) is None
    assert key(raw, label, catalog_no).number == ""


def test_parsed_value_is_not_split():
    k = key("xxB 6993", "Odeon (LC 0015)", "O-8613")
    assert k.key == "lindstrom|B|6993|"
    assert not k.uncertain


def test_value_without_removed_parts_is_not_split():
    # "T. M 52462" (Homocord) is one unparsed matrix, not a combined value.
    assert split("T. M 52462", "Homocord", None) is None
    assert key("T. M 52462", "Homocord").number == ""


def test_letters_before_a_bare_number_are_its_prefix():
    k = key("7-52002 A 8346", "Gramophone Concert Record", "G.C.-7-52002")
    assert k.key == "gramophone|A|8346|"


def test_unparseable_letters_before_a_bare_number_keep_the_value_raw():
    # The letters may be the prefix: dropping them would key a different matrix.
    assert split("7-52002 T M 52462", "Homocord", "7-52002") is None


def test_letters_after_the_only_number_keep_the_value_raw():
    # "AG" may be a mark or a suffix: neither reading is safe, so the value stays raw
    # (not keyed "A|8346|AG", which would split A 8346).
    assert split("A 8346  AG  7-52002", "His Master's Voice", "7-52002") is None
    assert split("7-52002 1630 b", "Gramophone", "7-52002") is None


@pytest.mark.parametrize("label", ['"Gramola" Record (LC 0011)', "La @Voz de su Amo (LC 0004)",
                                   'Disco "Grammofono" (LC 0006)', "La Voce Del Padrone"])
def test_gramophone_companies_share_the_gramophone_scope(label):
    # Owner's decision of 2026-12-12 (issue #104): these labels are Gramophone Co. labels.
    assert key("A 8346", label).key == key("A 8346", "His Master's Voice (LC 0002)").key == "gramophone|A|8346|"


# --- Lindström-shaped values on any label (#104 part a) ------------------------------

def test_lindstrom_shape_on_decca_is_lindstrom():
    k = key("XXB 6993", "Decca", "29012")
    assert (k.key, k.uncertain) == ("lindstrom|B|6993|", True)


def test_lindstrom_shape_on_placeholder_label():
    assert key("xxB 7098", "ZZ [Label unbekannt]").key == "lindstrom|B|7098|"


def test_plain_series_without_size_code_keeps_label_scope():
    assert key("B 6993", "Decca").key == "decca|B|6993|"


def test_fonotipia_size_prefix_is_not_lindstrom():
    assert key("xPh 1234", "Decca").key == "decca|XPH|1234|"


def test_lindstrom_take_and_dubbing_on_decca():
    k = key("XXB6995-3-O", "Decca", "29012")
    assert (k.key, k.take) == ("lindstrom|B|6995|", 3)


def test_lindstrom_shape_not_applied_on_jumbo_record():
    assert key("XBO 2161", "Jumbo-Record (LC 0401)").key == "label:89|XBO|2161|"


def test_lindstrom_shape_not_applied_on_jumbola_record():
    k = key("xBe 4622-2", "Jumbola-Record")
    assert k.scope == "label:159"
    assert k.family == "generic"


def test_lindstrom_shape_still_applies_on_decca_next_to_the_exceptions():
    assert key("XXB 6993", "Decca").key == "lindstrom|B|6993|"


def test_lindstrom_label_unchanged():
    k = key("xxB 6993", "Odeon", "O-8613")
    assert (k.key, k.uncertain) == ("lindstrom|B|6993|", False)


# --- Rule 3: "Side A" prefix without colon (#60) ------------------------------------

def test_side_prefix_with_dash():
    k = key("Side A - 10127-2", "Victor")
    assert (k.key, k.take) == ("label:14||10127|", 2)


def test_side_prefix_with_space_before_number():
    assert key("side B 2554", "Victor").key == "label:14||2554|"


def test_side_glued_to_matrix_stays_raw():
    assert "|raw:" in key("Side A5941", "Victor").key


def test_side_prefix_with_colon_unchanged():
    assert key("Side A: A 8346", "Victor").key == "label:14|A|8346|"


# --- Gramophone catalogue-number shapes are not matrices (#131) ---------------------

@pytest.mark.parametrize("value", ["4-32247", "7-52002", "GC-2-52696", "2 - 52696", "32-1235", "G.C.-9-13979"])
def test_gramophone_catalogue_shape_is_not_a_matrix(value):
    assert not key(value, "Disque Pour Gramophone", catalog_no="U 3").linkable


def test_gramophone_catalogue_shape_in_a_combined_value_leaves_the_matrix():
    assert key("7-52002 A 8346", "Gramophone", catalog_no="054127").key == "gramophone|A|8346|"
    assert key("2-52696 11258b", "Gramophone Concert Record", catalog_no="G.C.-2-52696").key == "gramophone||11258|b"
    assert key("32-1232 / Cc 18857", "His Master's Voice", catalog_no="D 1234").key == "gramophone|CC|18857|"


@pytest.mark.parametrize("value, k", [("12849-3", "gramophone||12849|"), ("Cc 12849-3", "gramophone|CC|12849|"),
                                      ("02249½v", "gramophone||02249½|v")])
def test_gramophone_matrices_keep_their_keys(value, k):
    assert key(value, "His Master's Voice").key == k


def test_catalogue_shape_outside_the_family_stays_a_matrix():
    assert key("4-32247", "Victor").linkable


def test_gramophone_catalogue_shape_falls_back_to_a_variant():
    assert key("4-32247", "Disque Pour Gramophone", catalog_no="U 3", variants=["16534u"]).key == "gramophone||16534|u"

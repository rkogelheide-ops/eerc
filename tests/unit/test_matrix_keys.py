# Matrix keys with context (issue #104): the label registry decides the scope,
# the record's own catalogue number is not a matrix, combined run-outs are split.

import pytest

from catalogue.labels import default_registry
from catalogue.matrix_keys import derive_key, is_catalog_number, matrix_normalizer_version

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
    assert key("A 8346", '"Gramola" Record (LC 0011)').scope == "label:260"


def test_unknown_label_scope_is_cleaned_name():
    assert key("1234", "Foophon Records").scope == "generic:foophon"


def test_placeholder_label_keeps_raw_scope():
    assert key("1234", "ZZ [Label unbekannt]").scope == "generic:zz [label unbekannt]"


def test_version_includes_registry_digest():
    version = matrix_normalizer_version(REGISTRY)
    assert version.startswith("6.")
    assert version == f"6.{REGISTRY.digest[:8]}"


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

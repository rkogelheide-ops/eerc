# Matrix keys with context (issue #104): the label registry decides the scope,
# the record's own catalogue number is not a matrix, combined run-outs are split.

from catalogue.labels import default_registry
from catalogue.matrix_keys import derive_key, matrix_normalizer_version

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

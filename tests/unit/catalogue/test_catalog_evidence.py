# Evidence tool for label and catalogue-number normalisation: baseline key and measuring.

from catalogue.catalog_evidence import GroundTruthPair, catalog_shape, crude_key, measure


def pair(label_a, catalog_a, label_b, catalog_b, n=1):
    return GroundTruthPair(n, n + 100, "bnf", "dnb", label_a, label_b, catalog_a, catalog_b,
                           "Title", "Title", "equal")


def test_crude_key_is_label_plus_letters_and_digits():
    assert crude_key("Odéon", "O-2181") == {"odeon|o2181"}


def test_crude_key_needs_label_and_number():
    assert crude_key(None, "1") == set()
    assert crude_key("Odeon", None) == set()
    assert crude_key("Odeon", " - ") == set()


def test_measure_counts_same_different_and_no_key():
    pairs = [pair("Odeon", "O-2181", "ODEON", "O 2181", 1),
             pair("Odeon", "O-2181", "Odeon", "O-2182", 2),
             pair(None, "O-2181", "Odeon", "O-2181", 3)]
    m = measure(pairs, crude_key)
    assert (m.same, m.different, m.no_key) == (1, 1, 1)
    assert [p.record_a for p in m.examples["different"]] == [2]


def test_measure_keeps_at_most_ten_examples():
    m = measure([pair("A", "1", "A", "1", n) for n in range(15)], crude_key)
    assert m.same == 15 and len(m.examples["same"]) == 10


def test_catalog_shape_maps_digits_and_letters():
    assert catalog_shape("E. G. 1133") == "A. A. 9999"
    assert catalog_shape("19714 (2m)") == "99999 (9A)"
    assert catalog_shape("Sp.B 41807") == "AA.A 99999"

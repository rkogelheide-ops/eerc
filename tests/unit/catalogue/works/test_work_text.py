# Text normalisation for work matching (catalogue.works.text).

import pytest

from catalogue.works.text import composer_key, normalize, trigram_similarity


@pytest.mark.parametrize("raw,expected", [
    ("L'Arlésienne", "arlesienne"),
    ("Der Graf von Luxemburg", "graf von luxemburg"),
    ("Straße", "strasse"),
    ("O mio babbino caro!", "o mio babbino caro"),
    ("  Vissi  D'arte ", "vissi d arte"),
    ("The", "the"),          # an article alone stays
])
def test_normalize(raw, expected):
    assert normalize(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("Puccini, Giacomo", "puccini"),
    ("Giacomo Puccini", "puccini"),
    ("G. Puccini", "puccini"),
    ("Puccini", "puccini"),
    ("Lehár, Franz", "lehar"),
    ("Strauss, Johann (Sohn)", "strauss"),
    ("", None),
    ("  ", None),
])
def test_composer_key(raw, expected):
    assert composer_key(raw) == expected


def test_trigram_similarity():
    assert trigram_similarity("babbino caro", "babbino caro") == 1.0
    assert trigram_similarity("O mio babbino caro", "O mio babino caro") > 0.6
    assert trigram_similarity("babbino caro", "Sonny boy") < 0.2
    assert trigram_similarity("", "x") == 0.0

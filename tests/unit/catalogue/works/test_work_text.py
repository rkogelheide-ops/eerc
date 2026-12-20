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
    # a trailing phrase after the comma is no forename (#163)
    ("di Ruggiero Leoncavallo, scritta espressamente per il Grammofono", "leoncavallo"),
    ("J. S. Bach (1685-1750), arrangt Wilhelm Kempff", "bach"),
    ("Johann Strauss, der Erste", "strauss"),
    ("George Gershwin, creiert von Erry-Merry", "gershwin"),
    ("hudba: B. Smetana, slova: K. Sabina", "smetana"),
    # real compound surnames and inverted forms stay
    ("de Sylva, Buddy", "de sylva"),
    ("Borel-Clerc, Charles", "borel clerc"),
    ("Rimskij-Korsakov, Nikolaj", "rimskij korsakov"),
    ("Strauss, Johann Baptist", "strauss"),
    ("Lehár, F.", "lehar"),
    ("La Fontaine, Jean de", "la fontaine"),      # a particle after the forename (GND form)
    ("Beethoven, Ludwig van", "beethoven"),
    # GND forms with additions after the forename keep their key
    ("Friedrich II., Preußen, König", "friedrich ii"),
    ("Sainte-Colombe, père", "sainte colombe"),
    ("Giovanni Maria, da Crema", "giovanni maria"),
    ("Stainlein-Saalenstein, Ludwig K... G... C...", "stainlein saalenstein"),
    ("Maria-Amadea, Sr.", "maria amadea"),
    ("Mikołaj, z Krakowa", "miko aj"),
    ("Attel de Luttange, Jean-François-Didier d'", "attel de luttange"),
])
def test_composer_key(raw, expected):
    assert composer_key(raw) == expected


def test_trigram_similarity():
    assert trigram_similarity("babbino caro", "babbino caro") == 1.0
    assert trigram_similarity("O mio babbino caro", "O mio babino caro") > 0.6
    assert trigram_similarity("babbino caro", "Sonny boy") < 0.2
    assert trigram_similarity("", "x") == 0.0


@pytest.mark.parametrize("raw", ["Ai͏̈da", "Aida​", "Ai­da", "﻿Aida", "Ai‌da"])
def test_invisible_characters_do_not_split_words(raw):
    # U+034F and the zero-width characters are not "combining" for Python: they used to become a space (#170).
    assert normalize(raw) == "aida"

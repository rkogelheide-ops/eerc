# Name keys and compatibility for linking parsed credits to persons by name.

import pytest

from catalogue.name_linking import NameKey, compatible, linkable, name_key


def test_name_key():
    assert name_key("Gigli, Beniamino") == name_key("Beniamino Gigli") == NameKey("gigli", ("beniamino",))
    assert name_key("Paul van Kempen") == name_key("Kempen, Paul van") == NameKey("kempen", ("paul",))
    assert name_key("comm. Aureliano Pertile") == NameKey("pertile", ("aureliano",))
    assert name_key("Lehár") == name_key("LEHAR") == NameKey("lehar", ())
    assert name_key("von Ullmann") == NameKey("ullmann", ())
    assert name_key("W. O. Ullmann") == name_key("W.O. Ullmann") == NameKey("ullmann", ("w", "o"))
    assert name_key("Dr. Prof. Hans Müller") == NameKey("muller", ("hans",))
    assert name_key("M.o Lieut. Carlo Sabajno") == NameKey("sabajno", ("carlo",))
    assert name_key("Willy Breuer (2)") == NameKey("breuer", ("willy",))
    assert name_key("Kapellmeister F. Kark") == NameKey("kark", ("f",))
    assert name_key("Herr Kapellmeister Kark") == NameKey("kark", ())
    assert name_key("Giuseppe De Luca") == name_key("De Luca, Giuseppe") == NameKey("luca", ("giuseppe",))
    assert name_key("") == NameKey("", ())


def test_compatible():
    walter = name_key("Goehr, Walter")
    assert compatible(name_key("W. Goehr"), walter)
    assert not compatible(name_key("R. Goehr"), walter)
    assert compatible(name_key("Goehr"), walter)
    assert compatible(walter, name_key("Goehr"))
    assert compatible(name_key("Benjamino Gigli"), name_key("Benjamino Gigli"))
    assert not compatible(name_key("Benjamino Gigli"), name_key("Gigli, Beniamino"))
    assert not compatible(name_key("Walter Goehr"), name_key("Walter Gieseking"))
    assert not compatible(name_key(""), name_key(""))


@pytest.mark.parametrize("name", [
    "Beniamino Gigli", "W. Goehr", "Puccini", "Paul van Kempen", "comm. Aureliano Pertile", "Max Kuttner",
])
def test_readable_credit_names_are_linkable(name):
    assert linkable(name)


@pytest.mark.parametrize("name", [
    "Orchestra with Crosby", "Gigli, tenor, Caniglia", "Gigli, Caniglia", "Conférence: Paul Nikolaus",
    "Müller; Schmidt", "I. Bayr. Schützenkapelle unt. persönl. Leitg. Hans Huber",
    "Hans Peter Maria Josef Müller", "", "  ",
])
def test_unreadable_credit_names_are_not_linkable(name):
    assert not linkable(name)


def test_abbreviations_and_suffixes_in_keys():
    assert name_key("Herm. Hoffmann") == NameKey("hoffmann", ("herm.",))
    assert name_key("Johann Strauss Jr.") == name_key("Strauss, Johann, Jr.") == NameKey("strauss", ("johann",), "jr")
    assert name_key("Alb. Joost sen.") == NameKey("joost", ("alb.",), "sr")


def test_abbreviation_agrees_only_with_what_it_abbreviates():
    assert compatible(name_key("Ferd. Hiller"), name_key("Ferdinand Hiller"))
    assert not compatible(name_key("Ferd. Hiller"), name_key("Hiller, Franz"))
    assert not compatible(name_key("Herm. Hoffmann"), name_key("Horst Hoffmann"))
    assert compatible(name_key("Jul. Otto"), name_key("J. Otto"))
    assert compatible(name_key("Jul. Otto"), name_key("Julius Otto"))
    assert not compatible(name_key("Johann Strauss Jr."), name_key("Johann Strauss Sr."))
    assert compatible(name_key("Johann Strauss"), name_key("Johann Strauss Jr."))


@pytest.mark.parametrize("name", ["Deutsch. Bass", "Alt. Deutsch", "Arr. Joyce", "Bearb. Seidler-Winkler"])
def test_descriptors_in_front_of_a_surname_are_not_linkable(name):
    assert not linkable(name)


@pytest.mark.parametrize("credit,variant", [
    ("Hans-J. Müller", "Hans Müller"), ("Ray-Barton-I. Green", "Ray Green"), ("Edw. Smith", "Ed Smith"),
])
def test_a_full_name_that_starts_an_abbreviation_does_not_agree(credit, variant):
    assert not compatible(name_key(credit), name_key(variant))
    assert not compatible(name_key(variant), name_key(credit))


def test_more_titles_are_no_given_names():
    assert name_key("Generalmusikdirektor Hermann Abendroth") == NameKey("abendroth", ("hermann",))
    assert name_key("Gebrüder Wolf") == name_key("Capt. Wolf") == name_key("Rev. Wolf") == NameKey("wolf", ())

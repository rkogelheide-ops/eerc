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

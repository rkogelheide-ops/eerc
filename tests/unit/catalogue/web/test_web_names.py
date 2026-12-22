import pytest
from flask import render_template_string

from catalogue.web.names import display_name


@pytest.mark.parametrize("stored, shown", [
    ("Cleva, Fausto", "Fausto Cleva"),
    ("Breuer, Franz Josef", "Franz Josef Breuer"),
    ("Beethoven, Ludwig van", "Ludwig van Beethoven"),
    ("  Cleva ,  Fausto  ", "Fausto Cleva"),
    ("Samuel Vigoda", "Samuel Vigoda"),
    ("Friedrich II., Preußen, König", "Friedrich II., Preußen, König"),
    ("Cleva,", "Cleva,"),
    (", Fausto", ", Fausto"),
    ("Cleva,   ", "Cleva,   "),
    # A single I, V or X after the comma is an initial, not a numeral (#192).
    ("Romero, V.", "V. Romero"),
    ("David, I.", "I. David"),
    ("", ""),
    (None, None),
    # Guards, even for a GND name: a suffix or an ensemble after the comma.
    ("Joe Mares, Jr.", "Joe Mares, Jr."),
    ("Strauss Sohn, Sr", "Strauss Sohn, Sr"),
    ("Henry VIII, II.", "Henry VIII, II."),
    ("Orchester Des Deutschen Opernhauses, Berlin", "Orchester Des Deutschen Opernhauses, Berlin"),
    ("Les Baxter, His Chorus and Orchestra", "Les Baxter, His Chorus and Orchestra"),
])
def test_display_name_of_gnd_names(stored, shown):
    assert display_name(stored, "gnd") == shown


@pytest.mark.parametrize("stored, shown", [
    ("Lionel, Guy", "Guy Lionel"),
    ("Torri, Rosina", "Rosina Torri"),
    ("Romero, V.", "V. Romero"),
    ("Glyndebourne festival opera, Chorus", "Glyndebourne festival opera, Chorus"),
    ("Joe Mares, Jr.", "Joe Mares, Jr."),
])
def test_display_name_of_library_names(stored, shown):
    """Names from library credits (BnF, SBN, DNB) are stored surname first, like GND names (#192)."""
    assert display_name(stored, "library") == shown


@pytest.mark.parametrize("source", [None, "wikidata"])
@pytest.mark.parametrize("stored", [
    "Joe Mares, Jr.",
    "Orchester Des Deutschen Opernhauses, Berlin",
    "Les Baxter, His Chorus and Orchestra",
    "Cleva, Fausto",          # not known to come from GND: shown as stored
    "Johann Strauss, Vater",  # a Wikidata label with a comma
])
def test_names_not_from_gnd_are_shown_as_stored(stored, source):
    assert display_name(stored, source) == stored


def test_display_name_filter(client):
    with client.application.test_request_context("/"):
        assert render_template_string('{{ "Cleva, Fausto" | display_name("gnd") }}') == "Fausto Cleva"
        assert render_template_string('{{ "Cleva, Fausto" | display_name }}') == "Cleva, Fausto"

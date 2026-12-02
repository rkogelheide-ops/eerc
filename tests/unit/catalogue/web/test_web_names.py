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
    ("", ""),
    (None, None),
])
def test_display_name(stored, shown):
    assert display_name(stored) == shown


def test_display_name_filter(client):
    with client.application.test_request_context("/"):
        assert render_template_string('{{ "Cleva, Fausto" | display_name }}') == "Fausto Cleva"

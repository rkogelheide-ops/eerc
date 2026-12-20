# Raw source values cleaned the same way everywhere (catalogue.clean): invisible characters,
# cataloguing placeholders instead of titles, and dates too vague to name a year.

import pytest

from catalogue.clean import is_placeholder_title, precise_years, strip_invisible
from catalogue.importers.model import MentionData


@pytest.mark.parametrize("raw, expected", [
    ("Ai͏̈da", "Aïda"),            # combining grapheme joiner (#170)
    ("नाच तोडा गत​", "नाच तोडा गत"),          # zero-width space
    ("Ba­nane", "Banane"), ("﻿Aida", "Aida"),
    ("क्‍ष", "क्‍ष"),                     # zero-width joiner carries meaning in Indic scripts: kept
])
def test_strip_invisible(raw, expected):
    assert strip_invisible(raw) == expected


@pytest.mark.parametrize("title", [
    "[Titre ?]", "Titre ?", "[Titre à translittérer]", "[titre à translitérer] / [titre à translitérer]",
    "[titre à tranlitérer]", "[Sans titre]", "Sans titre", "[ohne Titel]", "[keine Angaben]", "[ohne Angaben]",
    "[nicht lesbar]", "[Keine Transliteration möglich]", "[...]", "[?]", "Unknown Title", "Untitled",
    "Unknown Title ( 其一 )", "Unknown Title（其四）", "Unknown Title - Part 2", "Unknown Title - 3", " untitled. ",
])
def test_placeholder_titles(title):
    assert is_placeholder_title(title)


@pytest.mark.parametrize("title", [
    "[Orphée et Eurydice]", "[Altes Tempellied]", "Untitled Blues", "Titre de gloire", "Ohne Titel und ohne Worte",
    "Unknown Title of a Song", "Aida", "",
])
def test_real_titles_are_not_placeholders(title):
    assert not is_placeholder_title(title)


def test_mention_data_cleans_its_title():
    def mention(title):
        return MentionData(matrix_raw="", label=None, catalog_no=None, title=title, date_text=None,
                           year_from=None, year_to=None, catalog_url=None)
    assert mention("[Titre ?]").title is None
    assert mention("Ai͏̈da").title == "Aïda"
    assert mention(None).title is None


@pytest.mark.parametrize("year_from, year_to, expected", [
    (1907, 1907, True), (1906, 1908, True), (1907, None, True),     # within three calendar years (#221)
    (1906, 1909, False), (1900, 1959, False), (None, None, False),
])
def test_precise_years(year_from, year_to, expected):
    assert precise_years(year_from, year_to) is expected

import pytest

from catalogue.web.language import choose_language


@pytest.mark.parametrize("cookie,header,expected", [
    ("en", "de-DE,de;q=0.9", "en"),
    (None, "en-GB,en;q=0.9", "en"),
    (None, "fr-FR,fr;q=0.9", "de"),
    (None, None, "de"),
    ("xx", "en", "en"),
])
def test_choose_language(cookie, header, expected):
    assert choose_language(cookie, header) == expected


def test_single_enabled_language_wins_over_cookie_and_browser():
    assert choose_language("de", "de-DE,de;q=0.9", enabled=("en",)) == "en"


def test_disabled_language_cookie_is_ignored():
    assert choose_language("de", None, enabled=("en",)) == "en"

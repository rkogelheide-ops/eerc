from datetime import date

from catalogue.web.citation import composer_short, format_citation

FULL = dict(
    performer="Caruso, Enrico", title="Mattinata", composer="Leoncavallo",
    label="G&T", catalog_no="52034", matrix="2181h", platform="EERC",
    url="https://example.org/recording/12", accessed=date(2026, 11, 29),
)


def test_citation_german():
    assert format_citation("de", **FULL) == (
        "Caruso, Enrico, Mattinata (Leoncavallo), G&T 52034, Mx. Nr. 2181h. "
        "In: EERC, https://example.org/recording/12 (abgerufen am 29.11.2026)."
    )


def test_citation_english():
    assert format_citation("en", **FULL) == (
        "Caruso, Enrico, Mattinata (Leoncavallo), G&T 52034, Mx. no. 2181h. "
        "In: EERC, https://example.org/recording/12 (accessed 29 November 2026)."
    )


def test_citation_drops_missing_parts():
    assert format_citation(
        "en", performer=None, title="Vier Worte", composer=None, label=None,
        catalog_no=None, matrix="Be 7123", platform="EERC",
        url="https://e.org/recording/3", accessed=date(2026, 1, 2),
    ) == "Vier Worte, Mx. no. Be 7123. In: EERC, https://e.org/recording/3 (accessed 2 January 2026)."


def test_composer_short():
    assert composer_short("Leoncavallo, Ruggero") == "Leoncavallo"
    assert composer_short("Ralph Erwin") == "Ralph Erwin"

# Recording page: the dates the sources give, one value each with its sources.

from dataclasses import replace

from catalogue.web.model import RecordingPage
from tests.unit.catalogue.web.test_web_sides import _BASE


def page(*statements) -> RecordingPage:
    return RecordingPage(id=1, matrix_key="k", statements=tuple(statements), see_also=())


def test_years_dedupe_values_and_sources():
    slub = replace(_BASE, source_name="SLUB Dresden", date_text="[19xx]")
    discogs = replace(_BASE, source_name="Discogs", date_text=None, year_from=1937)
    years = page(slub, slub, discogs, discogs, replace(discogs, year_from=1940)).years
    assert years == (("[19xx]", ("SLUB Dresden",)), ("1937", ("Discogs",)), ("1940", ("Discogs",)))


def test_same_value_from_two_sources():
    years = page(replace(_BASE, source_name="A", year_from=1937), replace(_BASE, source_name="B", year_from=1937)).years
    assert years == (("1937", ("A", "B")),)


def test_years_empty_without_dates():
    assert page(_BASE).years == ()


def test_same_year_written_differently_agrees():
    p = page(replace(_BASE, source_name="DNB", date_text="[1937]", year_from=1937),
             replace(_BASE, source_name="Discogs", date_text="1937-05-00", year_from=1937))
    assert p.years_agree


def test_different_years_disagree():
    p = page(replace(_BASE, source_name="SLUB", date_text="[19xx]", year_from=1900),
             replace(_BASE, source_name="Discogs", date_text=None, year_from=1937))
    assert not p.years_agree

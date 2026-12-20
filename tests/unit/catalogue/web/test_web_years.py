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
    p = page(replace(_BASE, source_name="BnF", date_text="[1938]", year_from=1938, year_to=1938),
             replace(_BASE, source_name="Discogs", date_text=None, year_from=1947, year_to=1947))
    assert not p.years_agree


def test_range_containing_a_year_agrees_and_the_year_is_shown():
    # "1937-1939" does not contradict "[1938]", it contains it; the more specific date is shown (#65).
    p = page(replace(_BASE, source_name="A", date_text="1937-1939", year_from=1937, year_to=1939),
             replace(_BASE, source_name="B", date_text="[1938]", year_from=1938, year_to=1938))
    assert p.years_agree
    assert p.year_shown == "[1938]"


def test_ranges_without_a_common_year_disagree():
    p = page(replace(_BASE, source_name="A", date_text="1936-1937", year_from=1936, year_to=1937),
             replace(_BASE, source_name="B", date_text="1938", year_from=1938, year_to=1938))
    assert not p.years_agree


def test_vague_date_next_to_a_year_does_not_disagree():
    # A date that names no year ("[19xx]") reaches the page without date text or year (#221).
    p = page(replace(_BASE, source_name="SLUB", date_text=None, year_from=None, year_to=None),
             replace(_BASE, source_name="BnF", date_text="[1938]", year_from=1938, year_to=1938))
    assert p.years_agree
    assert p.years == (("[1938]", ("BnF",)),)
    assert p.year_shown == "[1938]"


def test_places_dedupe_values_and_sources():
    a = replace(_BASE, source_name="SBN", recording_place="Milano")
    b = replace(_BASE, source_name="Other", recording_place="Milano")
    c = replace(_BASE, source_name="SBN", recording_place="New York")
    assert page(a, _BASE, b, c).places == (("Milano", ("SBN", "Other")), ("New York", ("SBN",)))


def test_year_shown_is_the_first_date_when_all_are_equally_specific():
    p = page(replace(_BASE, source_name="DNB", date_text="[1937]", year_from=1937, year_to=1937),
             replace(_BASE, source_name="Discogs", date_text="1937-05-00", year_from=1937, year_to=1937))
    assert p.year_shown == "[1937]"

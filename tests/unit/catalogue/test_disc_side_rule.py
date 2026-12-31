# The rule of B5c (#381): an open credit links to the one person a copy credits on the same side.

import pytest

from catalogue.disc_side_links import decide
from catalogue.name_linking import IndexRows, build_person_index

JEAN, ROBERT = 1, 2


@pytest.fixture(scope="module")
def index():
    people = [dict(id=JEAN, name="Gilbert, Jean", kind="person", has_id=True),
              dict(id=ROBERT, name="Gilbert, Robert", kind="person", has_id=True)]
    # Jean is credited as a composer, Robert as a lyricist
    roles = [dict(person_id=JEAN, role_category="composer", n=3), dict(person_id=ROBERT, role_category="lyricist", n=3)]
    return build_person_index(IndexRows(people, [], roles))


def test_the_one_fitting_person(index):
    assert decide("Gilbert", "author", {JEAN: {"composer"}}, index) == (JEAN, "composer")


def test_a_category_of_its_own_stays(index):
    assert decide("Gilbert", "vocal", {JEAN: {"vocal"}}, index) == (JEAN, "vocal")


def test_two_fitting_persons_are_no_link(index):
    assert decide("Gilbert", "author", {JEAN: {"composer"}, ROBERT: {"lyricist"}}, index) is None


def test_the_given_name_picks_one_of_two(index):
    assert decide("R. Gilbert", "author", {JEAN: {"composer"}, ROBERT: {"lyricist"}}, index) == (ROBERT, "lyricist")


def test_ensembles_are_left_out(index):
    assert decide("Gilbert", "ensemble", {JEAN: {"composer"}}, index) is None


def test_an_author_needs_an_authoring_copy(index):
    assert decide("Gilbert", "author", {JEAN: {"vocal"}}, index) is None


def test_other_given_name_is_no_link(index):
    assert decide("Robert Gilbert", "author", {JEAN: {"composer"}}, index) is None


def test_unlinkable_name(index):
    # written small it is a word of a sentence, not a name (catalogue.name_linking.linkable)
    assert decide("gilbert", "author", {JEAN: {"composer"}}, index) is None

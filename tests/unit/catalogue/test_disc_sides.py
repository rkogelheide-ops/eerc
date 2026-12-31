# Sides of a disc compared by title (#254).

import pytest

from catalogue.disc_sides import DiscSide, match_sides, sides_of, titles_match

X, Y = "La peineta española", "Tus engaños"


def side(title, *ids, letter=None):
    return DiscSide(letter, title, frozenset(("k", i) for i in ids))


@pytest.mark.parametrize("a, b, expected", [
    ("Alte Kameraden : Marsch", "Alte Kameraden", True),
    ("CAPRICE VIENNOIS", "Capriccio viennese", True),
    ("Tus engaños", "La peineta española", False),
    ("Polacca n. 3", "Polacca n. 5", False),
    ("Suite, part II", "Suite, part 2", True),
    ("Suite, part 1", "Suite, part 2", False),
    ("Humoresque", "Humoresque op. 101 no. 7", True),      # only one title has numbers
])
def test_titles_match(a, b, expected):
    assert titles_match(a, b) is expected
    assert titles_match(b, a) is expected


def test_number_guard_can_be_left_out():
    assert titles_match("Polacca n. 3", "Polacca n. 5", numbers=False)


@pytest.mark.parametrize("empty", [None, "", "???"])
def test_empty_titles_never_match(empty):
    assert not titles_match(empty, empty)
    assert not titles_match(empty, "Line")


@pytest.mark.parametrize("a, b, expected", [
    ((side(X), side(Y)), (side(X), side(Y)), "join_titles"),
    ((side(X), side(Y)), (side(Y), side(X)), "join_titles"),
    # X is "Other" by its matrix, Y is Y by its title
    ((side(X, 1), side(Y)), (side(Y, 2), side("Other", 1)), "join_titles"),
    ((side(X, 1), side(Y)), (side(X, 9), side(Y)), "matrix_differs"),
    # one side contradicts, the other differs by title
    ((side("Line", 1), side("Faust: Duet")), (side("Line", 9), side("Faust: Waltz")), "matrix_differs"),
    ((side("Polacca n. 3"), side(Y)), (side("Polacca n. 5"), side(Y)), "numbers_differ"),
    ((side("Polacca n. 5"),) * 2, (side("Polacca n. 5"),) * 2, "titles_fit_both_ways"),
    ((side(X), side(Y)), (side(X), side("Line")), "one_title"),
    ((side(X), side(Y)), (side("Humoresque"), side("Cresta run")), "titles_differ"),
    ((side(X),), (side(X), side(Y)), "not_comparable"),
    ((side(X), side(None)), (side(X), side(Y)), "not_comparable"),
    ((), (), "not_comparable"),
])
def test_match_sides(a, b, expected):
    assert match_sides(a, b) == expected
    assert match_sides(b, a) == expected


def test_mentions_under_one_letter_are_one_side():
    k1, k2, k3 = (frozenset({("k", i)}) for i in (1, 2, 3))
    assert sides_of([("A", "Line", k1), ("A", "Line : tango", k2), ("B", "Nola", k3)]) == (
        DiscSide("A", "Line : tango", k1 | k2), DiscSide("B", "Nola", k3))      # the longest title


def test_mentions_without_letter_stay_apart():
    assert len(sides_of([(None, "Line", frozenset()), (None, "Nola", frozenset())])) == 2

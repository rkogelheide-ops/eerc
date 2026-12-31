# Sides of a disc compared by title (#254).

import pytest

from catalogue.disc_sides import DiscSide, Listed, match_sides, shared_sides, sides_of, titles_match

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


# Which entries of one disc share a side (#381).

K, K2 = ("k", "1234"), ("k", "1235")


def M(mention_id, record_id, title, *ids, letter=None, source="discogs"):
    return Listed(mention_id, record_id, letter, title, frozenset(ids), source)


def shared(*mentions):
    """The sides as sets of mention ids; checks that each is named after its lowest mention."""
    sides = {}
    for one in shared_sides(mentions):
        sides.setdefault(one.side_id, set()).add(one.mention_id)
    assert all(side_id == min(ids) for side_id, ids in sides.items())
    return {frozenset(ids) for ids in sides.values()}


def how(*mentions):
    return {one.mention_id: one.how for one in shared_sides(mentions)}


def test_same_matrix_shares_a_side():
    mentions = M(1, 10, "x", K), M(2, 20, "y", K)
    assert shared(*mentions) == {frozenset({1, 2})}
    assert how(*mentions) == {1: "matrix", 2: "matrix"}


def test_two_matrices_of_one_letter_are_one_side():
    assert shared(M(1, 10, "x", K, letter="A"), M(2, 10, "x", K2, letter="A"), M(3, 20, "x", K2)) == {
        frozenset({1, 2, 3})}


def test_title_joins_the_one_matching_side():
    mentions = M(1, 10, "Mon ange", K), M(2, 10, "Carioca", K2), M(3, 20, "Mon ange : slow")
    assert shared(*mentions) == {frozenset({1, 3})}
    assert how(*mentions) == {1: "matrix", 3: "title"}


def test_two_matching_titles_join_nothing():
    assert shared(M(1, 10, "Waltz", K), M(2, 10, "Waltz", K2), M(3, 20, "Waltz")) == set()


def test_letter_alone_never_joins():
    assert shared(M(1, 10, "Mon ange", K, letter="A"), M(2, 20, "Carioca", letter="A")) == set()


def test_swapped_letters_follow_the_title():
    assert shared(M(1, 10, "Mon ange", K, letter="A"), M(2, 10, "Carioca", K2, letter="B"),
                  M(3, 20, "Carioca", letter="A")) == {frozenset({2, 3})}


@pytest.mark.parametrize("ids", [(), (K,)])
def test_two_sides_of_one_record_never_share_a_side(ids):
    assert shared(M(1, 10, "Waltz", *ids, letter="A"), M(2, 10, "Waltz", letter="B")) == set()


@pytest.mark.parametrize("wrong", [(1, 2), (5, 6)])
def test_a_wrong_letter_does_not_bridge_the_two_sides_of_a_record(wrong):
    # DNB 138066 lists both matrices of a disc under B; it stays alone, the correct copies keep their sides.
    one, two = wrong
    assert shared(
        M(one, 10, "Lobe den Herrn", K, letter="B"), M(two, 10, "Lobe den Herrn", K2, letter="B"),
        M(3, 20, "Glocken", K, letter="A"), M(4, 20, "Lobe den Herren", K2, letter="B"),
        M(7, 30, "Glocken", K, letter="A"), M(8, 30, "Lobe den Herren", K2, letter="B")) == {
        frozenset({3, 7}), frozenset({4, 8}), frozenset(wrong)}


def test_entries_without_any_matrix_join_by_title():
    mentions = M(1, 10, "Mon ange"), M(2, 20, "Mon ange")
    assert shared(*mentions) == {frozenset({1, 2})}
    assert how(*mentions) == {1: "title", 2: "title"}


@pytest.mark.parametrize("source, ids, joined", [
    ("dnb", (), False), ("slub", (), False),        # one entry per side: A and B are two sides
    ("dnb", (K,), False),
    ("discogs", (), True),                          # whole records: two releases may letter them differently
])
def test_a_common_subtitle_does_not_join_the_two_side_entries_of_a_disc(source, ids, joined):
    a = M(1, 10, 'Alles, alles tu\' ich aus Liebe : Walzer aus der Ufa-Tonfilmoperette "Boccaccio"', *ids,
          letter="A", source=source)
    b = M(2, 20, 'Strahlende Sonne, lachenden Frühling : Tango aus der Ufa-Tonfilmoperette "Boccaccio"',
          letter="B", source=source)
    assert titles_match(a.title, b.title)
    assert bool(shared(a, b)) is joined


def test_side_entries_of_two_copies_share_a_side():
    assert shared(M(1, 10, "Mon ange", letter="A", source="dnb"), M(2, 20, "Mon ange", letter="A", source="dnb"),
                  M(3, 30, "Mon ange", letter="B", source="slub")) == {frozenset({1, 2, 3})}


def test_missing_title_joins_nothing():
    assert shared(M(1, 10, "Mon ange", K), M(2, 20, None)) == set()

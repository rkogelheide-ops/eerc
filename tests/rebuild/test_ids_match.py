"""The assignment of registry IDs to a build's groups (pure, no database)."""

from rebuild.ids_match import Pair, assign


def test_identical_groups_keep_their_ids():
    a = assign([Pair(1, 101, False, 3), Pair(2, 102, False, 1)], [1, 2], {1: 3, 2: 1}, {101: 3, 102: 1})
    assert a.carried == {101: 1, 102: 2}
    assert a.redirects == {} and a.gone == set()
    assert a.final_id(101) == 1 and a.final_id(103) == 103


def test_a_group_that_lost_one_of_ten_members_keeps_its_id():
    a = assign([Pair(1, 101, False, 9)], [1], {1: 10}, {101: 9})
    assert a.carried == {101: 1}


def test_split_larger_part_keeps_the_id_smaller_redirects_nothing():
    a = assign([Pair(1, 101, False, 7), Pair(1, 102, False, 3)], [1], {1: 10}, {101: 7, 102: 3})
    assert a.carried == {101: 1}
    assert 102 not in a.carried and a.redirects == {}


def test_merge_older_number_wins_other_redirects():
    a = assign([Pair(1, 101, False, 4), Pair(2, 101, False, 4)], [1, 2], {1: 4, 2: 4}, {101: 8})
    assert a.carried == {101: 1}
    assert a.redirects == {2: 101}


def test_anchor_beats_overlap():
    a = assign([Pair(1, 101, True, 0), Pair(2, 101, False, 5)], [1, 2], {1: 3, 2: 5}, {101: 5})
    assert a.carried[101] == 1 and 101 in a.by_anchor
    assert a.redirects == {2: 101}


def test_overlap_below_half_does_not_carry():
    a = assign([Pair(1, 101, False, 4)], [1], {1: 10}, {101: 10})
    assert a.carried == {}
    assert a.redirects == {1: 101}


def test_old_id_without_shared_members_is_gone():
    a = assign([], [1], {}, {})
    assert a.gone == {1} and a.carried == {} and a.redirects == {}


def test_redirect_goes_to_most_shared_then_lowest_id():
    a = assign([Pair(1, 105, False, 3), Pair(1, 104, False, 3), Pair(2, 104, True, 0), Pair(3, 105, True, 0)],
               [1, 2, 3], {1: 10}, {104: 20, 105: 20})
    assert a.carried == {104: 2, 105: 3}
    assert a.redirects[1] == 104


def test_combined_evidence_gives_a_split_id_to_the_larger_anchor_part():
    from rebuild.ids_match import combine
    pairs = combine([Pair(100, 4999, True, 0), Pair(100, 5000, True, 0),
                     Pair(100, 5000, False, 900), Pair(100, 4999, False, 10)])
    assert sorted(pairs, key=lambda p: p.new) == [Pair(100, 4999, True, 10), Pair(100, 5000, True, 900)]
    a = assign(pairs, [100], {100: 910}, {4999: 10, 5000: 900})
    assert a.carried == {5000: 100}

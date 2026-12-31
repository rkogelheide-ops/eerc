from catalogue.disc_copies import (MAX_KEY_UNITS, Unit, compare, doubtful_joins, group_copies, join_doubt, side_classes,
                                   without_matrices)


def u(records, keys, *sides):
    return Unit(tuple(records), frozenset(keys), tuple(frozenset(s) for s in sides))


A = {("r", 1), ("k", "KI|1067|")}
B = {("r", 2), ("k", "KI|1068|")}


def test_same_sides_join():
    left = u([1], ["k"], A, B)
    right = u([2], ["k"], {("k", "KI|1067|")}, {("r", 2)})
    assert compare(left, right) == "join"


def test_one_agreeing_side_is_another_coupling():
    assert compare(u([1], ["k"], A, B), u([2], ["k"], A, {("r", 9)})) == "one_side"


def test_no_agreeing_side():
    assert compare(u([1], ["k"], A, B), u([2], ["k"], {("r", 8)}, {("r", 9)})) == "different"


def test_side_without_identity_is_not_comparable():
    assert compare(u([1], ["k"], A, set()), u([2], ["k"], A, B)) == "not_comparable"


def test_single_side_is_not_comparable():
    assert compare(u([1], ["k"], A), u([2], ["k"], A, B)) == "not_comparable"


def test_album_with_more_sides():
    album = u([2], ["k"], A, B, {("r", 5)}, {("r", 6)})
    assert compare(u([1], ["k"], A, B), album) == "side_count"


def test_copies_of_a_side_count_once():
    dnb = u(
        [1, 2, 3, 4],
        ["k"],
        {("r", 1)},
        {("r", 2)},
        {("r", 1), ("k", "KI|1067|")},
        {("r", 2)},
    )
    assert len(side_classes(dnb.sides)) == 2
    assert compare(dnb, u([5], ["k"], A, B)) == "join"


def test_unit_with_two_numbers_does_not_chain_issues():
    units = [u([1], ["x"], A, B), u([2], ["x", "y"], A, B), u([3], ["y"], A, B)]
    g = group_copies(units, set(), set())
    assert g.merged == []
    assert g.unmerged["several_numbers"] == [(0, 1, 2)]


def test_copies_with_shared_key_merge():
    units = [u([1], ["x"], A, B), u([2], ["x"], A, B), u([3], ["x", "y"], A, B)]
    g = group_copies(units, set(), set())
    assert g.merged == [(0, 1, 2)]


def test_rejected_pair_keeps_group_apart():
    units = [u([1], ["x"], A, B), u([2], ["x"], A, B), u([3], ["x"], A, B)]
    g = group_copies(units, {frozenset((1, 3))}, set())
    assert g.merged == []
    # Reported once: the group, not also the rejected pair inside it.
    assert g.unmerged["decision"] == [(0, 1, 2)]


def test_rejected_pair_outside_a_group_is_reported_as_pair():
    units = [u([1], ["x"], A, B), u([2], ["x"], A, B)]
    g = group_copies(units, {frozenset((1, 2))}, set())
    assert g.merged == []
    assert g.unmerged["decision"] == [(0, 1)]


def test_confirmed_edge_does_not_waive_common_key_of_rule_chain():
    # The rule chain x / x+y / y shares no key; a confirmation from a fourth unit does not save it.
    units = [u([1], ["x"], A, B), u([2], ["x", "y"], A, B), u([3], ["y"], A, B), u([4], ["z"], A)]
    g = group_copies(units, set(), {frozenset((1, 4))})
    assert g.unmerged["several_numbers"] == [(0, 1, 2)]
    assert g.merged == [(0, 3)]


def test_confirmed_pair_joins_without_rule():
    g = group_copies([u([1], ["x"], A), u([2], ["y"], B)], set(), {frozenset((1, 2))})
    assert g.merged == [(0, 1)]


def test_oversized_key_is_reported():
    units = [u([i], ["x"], A, B) for i in range(MAX_KEY_UNITS + 1)]
    g = group_copies(units, set(), set())
    assert g.merged == []
    assert len(g.unmerged["key_too_large"]) == 1


def test_pair_reasons_are_reported():
    g = group_copies([u([1], ["x"], A, B), u([2], ["x"], A, {("r", 9)})], set(), set())
    assert g.unmerged["one_side"] == [(0, 1)]


def test_join_on_disc_number_in_matrix_key_is_doubtful():
    # Discogs often lists the catalogue number with a side letter as the matrix.
    col = ["columbia#|39750|"]
    sides = ({("r", 1), ("k", "|39750|A")}, {("r", 2), ("k", "|39750|B")})
    assert join_doubt(u([1], col, *sides), u([2], col, *sides)) == "number_in_matrix"


def test_join_on_raw_recordings_only_is_doubtful():
    sides = ({("r", 5)}, {("r", 6)})
    assert join_doubt(u([1], ["decca#F|43098|"], *sides), u([2], ["decca#F|43098|"], *sides)) == "raw_only"


def test_join_with_one_raw_side_is_doubtful():
    # One genuine side and one raw side: the join rests on one side only.
    sides = ({("r", 5)}, {("r", 2), ("k", "KI|1068|")})
    assert join_doubt(u([1], ["k#|1|"], *sides), u([2], ["k#|1|"], *sides)) == "raw_only"


def test_join_with_one_number_side_is_doubtful():
    col = ["columbia#|39750|"]
    sides = ({("r", 1), ("k", "W|1234|")}, {("r", 2), ("k", "|39750|B")})
    assert join_doubt(u([1], col, *sides), u([2], col, *sides)) == "number_in_matrix"


def test_join_with_raw_and_number_sides_mixes_reasons():
    col = ["columbia#|39750|"]
    sides = ({("r", 5)}, {("r", 2), ("k", "|39750|B")})
    assert join_doubt(u([1], col, *sides), u([2], col, *sides)) == "raw_or_number"


def test_join_with_genuine_sides_is_not_doubtful():
    assert join_doubt(u([1], ["k#|1|"], A, B), u([2], ["k#|1|"], A, B)) is None


def test_doubtful_joins_lists_merged_groups_by_reason():
    raw = ({("r", 5)}, {("r", 6)})
    units = [u([1], ["x#|1|"], A, B), u([2], ["x#|1|"], A, B), u([3], ["y#|2|"], *raw), u([4], ["y#|2|"], *raw)]
    g = group_copies(units, set(), set())
    assert doubtful_joins(units, g.merged) == {"raw_only": [(2, 3)]}


def test_joined_pairs_are_named():
    units = [u([1], ["k"], A, B), u([2], ["k"], A, B), u([3], ["k"], A, {("r", 9)}), u([4], ["x"], A)]
    found = group_copies(units, rejected=set(), confirmed={frozenset({3, 4})})
    assert found.joined == {(0, 1): "join", (2, 3): "confirmed"}


def test_without_matrices_decides_nothing():
    unit = u([1], ["k"], A, B)
    bare = without_matrices(unit)
    assert (bare.records, bare.keys, bare.sides) == (unit.records, unit.keys, (frozenset(), frozenset()))
    assert compare(bare, bare) == "not_comparable"

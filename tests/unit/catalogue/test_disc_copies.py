from catalogue.disc_copies import MAX_KEY_UNITS, Unit, compare, group_copies, side_classes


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
    assert (0, 1, 2) in g.unmerged["decision"]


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

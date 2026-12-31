from catalogue.disc_merge import Side, assign_discs, group_sides, plan_from


def side(rid, own, disc=None, source="dnb", labels=(), order_no=None):
    return Side(rid, source, own, own if disc is None else disc, frozenset(labels), order_no, f"x{rid}")


def sides_of(*items):
    return {s.record_id: s for s in items}


def test_pair_merges_to_lowest_own_disc():
    sides = sides_of(side(1, 20), side(2, 10))
    g = group_sides(sides, [(1, 2)], set(), set())
    assert g.merged == [(1, 2)]
    assert assign_discs(sides, g.merged) == {1: 10, 2: 10}


def test_existing_merge_keeps_its_survivor():
    sides = sides_of(side(1, 10, disc=20), side(2, 20, disc=20))
    g = group_sides(sides, [(1, 2)], set(), set())
    assert assign_discs(sides, g.merged) == {1: 20, 2: 20}


def test_group_of_three_dnb_is_not_merged():
    sides = sides_of(side(1, 1), side(2, 2), side(3, 3))
    g = group_sides(sides, [(1, 2), (2, 3)], set(), set())
    assert g.merged == []
    assert g.unmerged["size"] == [(1, 2, 3)]


def test_slub_album_split_by_order_number():
    sides = sides_of(*[side(i, i, source="slub", order_no=o)
                       for i, o in [(1, "7625"), (2, "7625"), (3, "7626"), (4, "7626")]])
    links = [(a, b) for a in range(1, 5) for b in range(a + 1, 5)]
    g = group_sides(sides, links, set(), set())
    assert g.merged == [(1, 2), (3, 4)]
    assert g.unmerged.get("size", []) == []


def test_slub_album_leftover_is_reported():
    sides = sides_of(*[side(i, i, source="slub", order_no=o)
                       for i, o in [(1, "7625"), (2, "7625"), (3, "7626")]])
    g = group_sides(sides, [(1, 2), (1, 3), (2, 3)], set(), set())
    assert g.merged == [(1, 2)]
    assert g.unmerged["size"] == [(3,)]


def test_cross_label_pair_stays_apart():
    sides = sides_of(side(1, 1, labels={1}), side(2, 2, labels={2}))
    g = group_sides(sides, [(1, 2)], set(), set())
    assert g.merged == []
    assert g.unmerged["cross_label"] == [(1, 2)]
    sides = sides_of(side(1, 1, labels={1}), side(2, 2))
    assert group_sides(sides, [(1, 2)], set(), set()).merged == [(1, 2)]


def test_confirmed_overrides_cross_label():
    sides = sides_of(side(1, 1, labels={1}), side(2, 2, labels={2}))
    g = group_sides(sides, [], set(), {frozenset((1, 2))})
    assert g.merged == [(1, 2)]
    assert "cross_label" not in g.unmerged


def test_confirmed_overrides_cross_label_of_a_linked_pair():
    sides = sides_of(side(1, 1, labels={1}), side(2, 2, labels={2}))
    g = group_sides(sides, [(1, 2)], set(), {frozenset((1, 2))})
    assert g.merged == [(1, 2)]


def test_slub_pair_with_different_labels_merges():
    sides = sides_of(side(1, 1, source="slub", labels={1}, order_no="N1"),
                     side(2, 2, source="slub", labels={2}, order_no="N1"))
    g = group_sides(sides, [(1, 2)], set(), set())
    assert g.merged == [(1, 2)]
    assert "cross_label" not in g.unmerged


def test_confirmed_pair_bridging_two_linked_pairs_is_ignored():
    sides = sides_of(side(1, 1), side(2, 2), side(3, 3), side(4, 4))
    g = group_sides(sides, [(1, 2), (3, 4)], set(), {frozenset((2, 3))})
    assert g.merged == [(1, 2), (3, 4)]
    assert g.unmerged["decision"] == [(2, 3)]


def test_rejected_pair_stays_apart():
    sides = sides_of(side(1, 1), side(2, 2))
    g = group_sides(sides, [(1, 2)], {frozenset((1, 2))}, set())
    assert g.merged == []
    assert g.unmerged["decision"] == [(1, 2)]


def test_confirmed_same_source_pair_merges_without_link():
    sides = sides_of(side(1, 1), side(2, 2))
    assert group_sides(sides, [], set(), {frozenset((1, 2))}).merged == [(1, 2)]


def test_confirmed_other_source_or_unknown_record_is_ignored():
    sides = sides_of(side(1, 1), side(2, 2, source="slub"))
    g = group_sides(sides, [], set(), {frozenset((1, 2)), frozenset((1, 99))})
    assert g.merged == []
    assert g.unmerged == {}


def test_owner_leaving_moves_survivor():
    sides = sides_of(side(1, 10, disc=10), side(2, 20, disc=10), side(3, 30))
    g = group_sides(sides, [(2, 3)], set(), set())
    assert g.merged == [(2, 3)]
    assert assign_discs(sides, g.merged) == {1: 10, 2: 20, 3: 20}


def test_two_existing_groups_joining_take_lowest_kept():
    sides = sides_of(side(1, 10), side(2, 11, disc=10), side(3, 30), side(4, 31, disc=30))
    assert assign_discs(sides, [(1, 2, 3, 4)]) == {1: 10, 2: 10, 3: 10, 4: 10}


def test_new_group_takes_lowest_own_disc():
    sides = sides_of(side(1, 5), side(2, 6), side(3, 7))
    assert assign_discs(sides, [(2, 3)]) == {1: 5, 2: 6, 3: 6}


def test_slub_records_without_order_number_are_not_paired():
    sides = sides_of(*[side(i, i, source="slub", order_no=o)
                       for i, o in [(1, "7625"), (2, "7625"), (3, None), (4, None)]])
    links = [(a, b) for a in range(1, 5) for b in range(a + 1, 5)]
    g = group_sides(sides, links, set(), set())
    assert g.merged == [(1, 2)]
    assert g.unmerged["size"] == [(3,), (4,)]


class FakeRows:
    """Two DNB sides of one disc (1, 2) and a Discogs copy (3)."""

    def sides(self):
        return [{"id": i, "source": source, "own_disc": i, "disc": i, "external_id": f"e{i}", "labels": [],
                 "order_no": None} for i, source in ((1, "dnb"), (2, "dnb"), (3, "discogs"))]

    def dnb_links(self):
        return [{"id": 1, "target_id": 2}, {"id": 2, "target_id": None}]

    def shelfmarks(self):
        return []

    def keys(self):
        return [{"id": i, "disc_key": "f#1|"} for i in (1, 2, 3)]

    def mentions(self, ids):
        return [{"id": i, "recording_id": rec, "matrix_key": None, "title": None, "side": None}
                for i, rec in ((1, 1), (2, 2), (3, 1), (3, 2)) if i in ids]

    def decisions(self):
        return []


def test_plan_from_rows():
    p = plan_from(FakeRows())
    assert p.groups == [(1, 2, 3)]
    assert p.desired == {1: 1, 2: 1, 3: 1}
    assert p.missing_target == 1

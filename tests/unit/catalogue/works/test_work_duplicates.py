from catalogue.works.duplicates import Anchor, plan_merges
from catalogue.works.signals import work_signals
from catalogue.works.text import normalize


def a(id, title, key="leoncavallo", parent=None, titles=1, gnd=None, cat=None):
    return Anchor(id, gnd or str(id), key, frozenset({normalize(title)}), titles, parent, work_signals([title], cat, None))


def test_same_parent_merges_into_work_with_more_titles():
    assert plan_merges([a(1, "Vesti la giubba", parent=9), a(2, "Vesti la giubba", parent=9, titles=4)]) == [(2, 1)]


def test_neither_parent_merges():
    assert plan_merges([a(1, "Star dust", "carmichael"), a(2, "Star dust", "carmichael")]) == [(1, 2)]


def test_one_parent_does_not_merge_in_v1():
    assert plan_merges([a(1, "Vesti la giubba", parent=9), a(2, "Vesti la giubba")]) == []


def test_different_parents_never_merge():
    assert plan_merges([a(1, "Vorspiel", "wagner", parent=8), a(2, "Vorspiel", "wagner", parent=9)]) == []


def test_conflicting_catalogue_numbers_do_not_merge():
    assert plan_merges([a(1, "Christum wir sollen loben schon", "bach", cat="BWV 696"),
                        a(2, "Christum wir sollen loben schon", "bach", cat="BWV 611")]) == []


def test_generic_title_does_not_merge():
    assert plan_merges([a(1, "Adagio", "mozart"), a(2, "Adagio", "mozart")]) == []


def test_group_of_three_merges_into_one_keeper():
    pairs = plan_merges([a(1, "Liebesleid", "kreisler"), a(2, "Liebesleid", "kreisler", titles=3),
                         a(3, "Liebesleid", "kreisler")])
    assert sorted(pairs) == [(2, 1), (2, 3)]


def test_member_failing_against_another_is_left_out():
    pairs = plan_merges([a(1, "Liebesleid", "kreisler", titles=3, cat="op. 1"), a(2, "Liebesleid", "kreisler"),
                         a(3, "Liebesleid", "kreisler", cat="op. 2")])
    assert pairs == [(1, 2)]


def test_plan_does_not_depend_on_input_order():
    xs = [a(1, "Liebesleid", "kreisler"), a(2, "Liebesleid", "kreisler"), a(3, "Liebesleid", "kreisler")]
    assert plan_merges(xs) == plan_merges(list(reversed(xs)))


def test_children_of_duplicate_parents_merge_too():
    xs = [a(9, "Pagliacci"), a(10, "Pagliacci"),
          a(1, "Vesti la giubba", parent=9), a(2, "Vesti la giubba", parent=10)]
    assert plan_merges(xs) == [(1, 2), (10, 9)]      # keeper: lowest gnd in string order, "10" < "9"
    assert plan_merges(xs) == plan_merges(list(reversed(xs)))

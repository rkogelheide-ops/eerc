# Scoring a pair of records with an equal catalogue key (pure function).

from catalogue.disc_candidates import PairSide, evaluate_pair
from catalogue.linking import TITLE_THRESHOLD, title_similarity


def side(record_id=1, source_id=1, title="Flamingo", recordings=(), persons=(), years=(None, None),
         uncertain=False, generic=False, raw=()):
    return PairSide(record_id, source_id, title, frozenset(recordings), frozenset(persons), years[0], years[1],
                    uncertain, generic, frozenset(raw))


def test_one_support_and_nothing_against_is_confirmed():
    r = evaluate_pair(side(1, 1), side(2, 2), "same_label")
    assert r.status == "confirmed" and "title" in r.evidence


def test_no_support_is_candidate():
    r = evaluate_pair(side(1, 1, "Flamingo"), side(2, 2, "Ave Maria"), "same_label")
    assert r.status == "candidate" and r.evidence == {}


def test_disjoint_matrices_are_against():
    r = evaluate_pair(side(1, 1, recordings={10}), side(2, 2, recordings={11}), "same_label")
    assert r.status == "candidate" and "matrices_disjoint" in r.evidence


def test_years_far_apart_are_against():
    r = evaluate_pair(side(1, 1, years=(1910, 1912)), side(2, 2, years=(1925, 1925)), "same_label")
    assert r.status == "candidate" and "years_apart" in r.evidence and "title" in r.evidence


def test_years_close_are_neither():
    r = evaluate_pair(side(1, 1, "A", years=(1910, 1912)), side(2, 2, "B", years=(1915, 1915)), "same_label")
    assert r.evidence == {}


def test_parent_child_is_candidate_at_most():
    r = evaluate_pair(side(1, 1, recordings={10}), side(2, 2, recordings={10}), "parent_child")
    assert r.status == "candidate" and "shared_matrix" in r.evidence


def test_uncertain_key_needs_two_supports():
    one = evaluate_pair(side(1, 1, uncertain=True), side(2, 2), "same_label")
    assert one.status == "candidate"
    two = evaluate_pair(side(1, 1, recordings={10}, uncertain=True), side(2, 2, recordings={10}), "same_label")
    assert two.status == "confirmed"


def test_generic_label_needs_two_supports():
    one = evaluate_pair(side(1, 1, generic=True), side(2, 2, generic=True), "same_label")
    assert one.status == "candidate"
    two = evaluate_pair(side(1, 1, persons={5}, generic=True), side(2, 2, persons={5}, generic=True), "same_label")
    assert two.status == "confirmed" and {"title", "shared_person"} <= set(two.evidence)


def test_shared_matrix_with_other_disjoint_matrices_is_not_against():
    r = evaluate_pair(side(1, 1, "A", recordings={10, 11}), side(2, 2, "B", recordings={10, 12}), "same_label")
    assert r.status == "confirmed" and "matrices_disjoint" not in r.evidence


def test_raw_key_matrices_are_not_against():
    # Unparsed values written differently by two sources ("(CHAX 76-2A)" / "CHAX 76-2A")
    # get different raw-key recordings; that is no evidence of different matrices.
    r = evaluate_pair(side(1, 1, recordings={10}, raw={10}), side(2, 2, recordings={11}, raw={11}), "same_label")
    assert r.status == "confirmed" and "matrices_disjoint" not in r.evidence


def test_parsed_against_raw_key_matrix_is_not_against():
    r = evaluate_pair(side(1, 1, recordings={10}), side(2, 2, recordings={11}, raw={11}), "same_label")
    assert "matrices_disjoint" not in r.evidence


def test_disjoint_parsed_matrices_still_against_beside_raw_ones():
    r = evaluate_pair(side(1, 1, recordings={10, 20}, raw={20}), side(2, 2, recordings={11, 21}, raw={21}),
                      "same_label")
    assert r.status == "candidate" and r.evidence["matrices_disjoint"] == "1/1"


def test_shared_raw_key_matrix_is_support():
    r = evaluate_pair(side(1, 1, "A", recordings={10}, raw={10}), side(2, 2, "B", recordings={10}, raw={10}),
                      "same_label")
    assert r.status == "confirmed" and r.evidence["shared_matrix"] == "1"


def test_title_at_threshold_counts():
    a, b = "Flamingo Sleep Ave", "Flamingo"
    sim = title_similarity(a, b)
    r = evaluate_pair(side(1, 1, a), side(2, 2, b), "same_label")
    assert ("title" in r.evidence) == (sim >= TITLE_THRESHOLD)


def test_title_exactly_at_threshold_is_support(monkeypatch):
    monkeypatch.setattr("catalogue.disc_candidates.title_similarity", lambda a, b: TITLE_THRESHOLD)
    assert "title" in evaluate_pair(side(1, 1, "x"), side(2, 2, "y"), "same_label").evidence


def test_overlapping_years_alone_do_not_confirm():
    # Weak support (spec): recorded as evidence, but many discs share their years.
    r = evaluate_pair(side(1, 1, "A", years=(1910, 1912)), side(2, 2, "B", years=(1912, 1914)), "same_label")
    assert r.status == "candidate" and set(r.evidence) == {"year_overlap"}

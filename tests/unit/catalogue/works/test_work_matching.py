# Matching title segments to works (catalogue.works.matching).

import pytest

from catalogue.works.matching import WorkIndex, match
from catalogue.works.model import WorkMatch
from catalogue.works.text import normalize
from catalogue.works.titles import parse_title

TITLES = [
    (1, "O mio babbino caro", "preferred", "puccini"),
    (1, "O mein teures Väterchen", "translation", "puccini"),
    (2, "Gianni Schicchi", "preferred", "puccini"),
    (3, "Il trittico", "preferred", "puccini"),
    (4, "Vissi d'arte", "preferred", "puccini"),
    (5, "Tosca", "preferred", "puccini"),
    (6, "Sonny boy", "preferred", "henderson"),
    (7, "Ave Maria", "preferred", "schubert"),
    (8, "Ave Maria", "preferred", "gounod"),
    (9, "Mother o mine my dear", "preferred", None),
]


@pytest.fixture(scope="module")
def index():
    return WorkIndex.from_rows([(w, normalize(t), k, c) for w, t, k, c in TITLES], parents={1: 2, 2: 3, 4: 5})


def run(index, title, source="dnb", keys=(), side=None):
    return match(parse_title(title, source), set(keys), index, side)


def test_translation_title_links_aria(index):
    assert run(index, "O mein teures Väterchen", keys={"puccini"}) == [
        WorkMatch(1, "O mein teures Väterchen", "translation", "composer_exact", 0.9, False)]


def test_translation_part_of_title_links_as_translation(index):
    [m] = run(index, "Oh! My Beloved Daddy (O mio babbino caro)", "discogs", keys={"puccini"})
    assert (m.work_id, m.title_kind, m.method) == (1, "translation", "composer_exact")


def test_fuzzy_spelling(index):
    [m] = run(index, "O mio babino caro", keys={"puccini"})
    assert (m.work_id, m.method, m.title_kind) == (1, "composer_fuzzy", "original")
    assert 0.6 <= m.confidence < 0.9


def test_parent_only_when_aria_unknown(index):
    [m] = run(index, "Gianni Schicchi : Lauretta-Arie", "discogs", keys={"puccini"})
    assert (m.work_id, m.method, m.confidence) == (2, "parent_only", 0.5)


def test_both_sides_title_links_both_works_uncertain(index):
    found = run(index, "Vissi D'arte (Love And Music) / O Mio Babbino Caro (O My Beloved Daddy)", "discogs",
                keys={"puccini"})
    assert {(m.work_id, m.side_uncertain) for m in found} == {(4, True), (1, True)}


@pytest.mark.parametrize("side", ["B", "2", "Side 2"])
def test_known_side_picks_one_segment(index, side):
    found = run(index, "Vissi D'arte (Love And Music) / O Mio Babbino Caro (O My Beloved Daddy)", "discogs",
                keys={"puccini"}, side=side)
    assert [(m.work_id, m.side_uncertain) for m in found] == [(1, False)]


def test_unknown_side_value_counts_as_none(index):
    found = run(index, "Vissi D'arte / O Mio Babbino Caro", "discogs", keys={"puccini"}, side="X")
    assert {m.work_id for m in found} == {1, 4} and all(m.side_uncertain for m in found)


def test_potpourri_links_contained_in(index):
    [m] = run(index, "Fantasie : aus \"Tosca\", II. Teil", keys={"puccini"})
    assert (m.work_id, m.title_kind) == (5, "contained_in")


def test_composer_selects_among_same_titles(index):
    assert [m.work_id for m in run(index, "Ave Maria", keys={"gounod"})] == [8]


def test_short_title_without_composer_not_matched(index):
    assert run(index, "Ave Maria") == []


def test_title_only_unique_long_title(index):
    assert run(index, "Sonny boy") == []          # 2 words, 9 characters
    [m] = run(index, "Mother o mine my dear")
    assert (m.work_id, m.method, m.confidence) == (9, "title_only", 0.4)


def test_title_only_needs_a_unique_work(index):
    # "Ave Maria" is not long enough anyway; a long title shared by two works must not link.
    two = WorkIndex.from_rows([(1, "the long lost chord of mine", "preferred", "a"),
                               (2, "the long lost chord of mine", "preferred", "b")], parents={})
    assert match(parse_title("The long lost chord of mine", "dnb"), set(), two, None) == []


def test_other_composer_gets_no_link(index):
    assert run(index, "O mio babbino caro", keys={"verdi"}) == []


def test_movement_designation_is_not_a_work_title():
    # Real case (sample 2026-12-05): the GND variant "1. Satz" of Chopin's concerto no. 1
    # linked a side of concerto no. 2.
    index = WorkIndex.from_rows([(10, normalize("Allegro maestoso"), "preferred", "chopin"),
                                 (10, normalize("1. Satz"), "variant", "chopin")], parents={})
    segments = parse_title("Klavierkonzert Nr. 2 in F-moll, op. 21 : 1. Satz, 3. Teil", "dnb")
    assert match(segments, {"chopin"}, index, None) == []


def test_exact_title_shared_by_many_works_of_the_composer_is_ambiguous():
    index = WorkIndex.from_rows([(w, normalize("Ouvertüre"), "variant", "suppe") for w in range(20, 25)], parents={})
    assert match(parse_title("Ouvertüre", "dnb"), {"suppe"}, index, None) == []

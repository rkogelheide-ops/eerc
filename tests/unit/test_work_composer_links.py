# Rule W (#299): a surname-only credit in an authoring role is decided by the composer of the
# work linked to the same mention.

from catalogue.name_linking import _Group, _Index, name_key
from catalogue.work_composer_links import WorkLink, decide, shared_surname


def _index(persons: dict[int, tuple[str, set[str], bool]]) -> _Index:
    """id -> (name, authoring categories, has_id)."""
    by_surname: dict[str, dict[int, _Group]] = {}
    for pid, (name, _, _) in persons.items():
        key = name_key(name)
        by_surname.setdefault(key.surname, {})[pid] = _Group(firsts={key.given[0]} if key.given else set())
    return _Index(by_surname=by_surname, categories={p: set(c) for p, (_, c, _) in persons.items()},
                  composer_lyricist={}, has_id={p for p, (_, _, i) in persons.items() if i})


WAGNER, SIEGFRIED, JOHANN, JOSEF, RAVEL = 15, 16, 85, 1129, 900
IDX = _index({WAGNER: ("Wagner, Richard", {"composer"}, True), SIEGFRIED: ("Wagner, Siegfried", {"composer"}, True),
              JOHANN: ("Strauss, Johann", {"composer"}, True), JOSEF: ("Strauss, Josef", {"composer"}, True),
              RAVEL: ("Ravel, Maurice", {"composer"}, True)})


def test_surname_author_credit_links_to_the_work_composer():
    assert decide("Wagner", "author", [WorkLink(WAGNER, "composer_exact")], IDX) == (WAGNER, "composer")


def test_lyricist_and_arranger_credits_keep_their_category():
    assert decide("Wagner", "lyricist", [WorkLink(WAGNER, "parent_part")], IDX) == (WAGNER, "lyricist")
    assert decide("Wagner", "arranger", [WorkLink(WAGNER, "parent_part")], IDX) == (WAGNER, "arranger")
    assert decide("Wagner", "composer", [WorkLink(WAGNER, "parent_part")], IDX) == (WAGNER, "composer")


def test_missing_category_counts_as_author():
    assert decide("Wagner", None, [WorkLink(WAGNER, "composer_exact")], IDX) == (WAGNER, "composer")


def test_particle_and_sharp_s_credits_link():
    assert decide("von Wagner", "author", [WorkLink(WAGNER, "composer_exact")], IDX) == (WAGNER, "composer")
    assert decide("Strauß", "author", [WorkLink(JOHANN, "composer_exact")], IDX) == (JOHANN, "composer")


def test_names_with_a_given_name_or_initial_are_not_decided():
    assert decide("Richard Wagner", "author", [WorkLink(WAGNER, "composer_exact")], IDX) is None
    assert decide("R. Wagner", "author", [WorkLink(WAGNER, "composer_exact")], IDX) is None


def test_performing_credits_are_not_linked():
    assert decide("Ravel", "conductor", [WorkLink(RAVEL, "composer_exact")], IDX) is None


def test_excluded_methods_do_not_count():
    for method in ("title_only", "parent_only", "local", "recording_composer", "recording_majority",
                   "composer_prefix"):
        assert decide("Wagner", "author", [WorkLink(WAGNER, method)], IDX) is None


def test_composer_with_another_surname_does_not_count():
    assert decide("Wagner", "author", [WorkLink(RAVEL, "composer_exact")], IDX) is None


def test_two_fitting_composers_leave_the_credit_unlinked():
    links = [WorkLink(JOHANN, "composer_exact"), WorkLink(JOSEF, "composer_exact")]
    assert decide("Strauss", "author", links, IDX) is None


def test_the_same_composer_on_several_work_links_is_one_candidate():
    links = [WorkLink(WAGNER, "composer_exact"), WorkLink(WAGNER, "parent_part")]
    assert decide("Wagner", "author", links, IDX) == (WAGNER, "composer")


def test_fuzzy_only_does_not_count_for_a_shared_surname():
    assert shared_surname("strauss", IDX) and not shared_surname("ravel", IDX)
    assert decide("Strauss", "author", [WorkLink(JOSEF, "composer_fuzzy")], IDX) is None


def test_fuzzy_counts_with_another_method_for_a_shared_surname():
    links = [WorkLink(JOSEF, "composer_fuzzy"), WorkLink(JOSEF, "parent_part")]
    assert decide("Strauss", "author", links, IDX) == (JOSEF, "composer")


def test_fuzzy_counts_for_a_single_author_surname():
    assert decide("Ravel", "author", [WorkLink(RAVEL, "composer_fuzzy")], IDX) == (RAVEL, "composer")


def test_shared_surname_needs_ids_and_authoring_roles():
    idx = _index({1: ("Weill, Kurt", {"composer"}, True), 2: ("Weill, Kurt", {"composer"}, False),
                  3: ("Berg, Alban", {"composer"}, True), 4: ("Berg, Natanael", {"vocal"}, True)})
    assert not shared_surname("weill", idx)
    assert not shared_surname("berg", idx)
    assert decide("Weill", "author", [WorkLink(1, "composer_fuzzy")], idx) == (1, "composer")


def test_unreadable_segments_are_not_decided():
    assert decide("Orchestra with Crosby", "author", [WorkLink(WAGNER, "composer_exact")], IDX) is None
